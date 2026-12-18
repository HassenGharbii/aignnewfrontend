"""Classify a traffic event into a sub-category (subcategory.txt) then extract
structured fields from event_summary using vLLM. event_place and subject are
copied verbatim from the source event, never re-derived by the model.
"""

import json
import re
import time

import requests

from . import config


def log(*args):
    print(*args, flush=True)


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------
_CATEGORY_BLOCK_RE = re.compile(r'"([^"]+)"\s*:\s*\[(.*?)\]', re.DOTALL)
_STRING_RE = re.compile(r'"([^"]+)"')


def load_subcategories(path, category):
    """subcategory.txt is a loose (trailing-comma) JSON fragment, so it is parsed
    with regex instead of json.loads."""
    text = path.read_text(encoding="utf-8")
    for match in _CATEGORY_BLOCK_RE.finditer(text):
        if match.group(1) == category:
            return _STRING_RE.findall(match.group(2))
    raise ValueError(f"category {category!r} not found in {path}")


# ---------------------------------------------------------------------------
# vLLM calls (raw REST against its OpenAI-compatible API, so no client library)
# ---------------------------------------------------------------------------
def log_call_stats(model: str, elapsed: float, body: dict) -> None:
    """vLLM reports token counts and why it stopped generating. Logging them
    tells a merely slow call apart from one that ran into the context window:
    prompt_tokens at --max-model-len means the prompt was truncated, and
    finish_reason=length means generation was cut off rather than finishing.
    """
    usage = body.get("usage") or {}
    prompt_tokens = usage.get("prompt_tokens") or 0
    generated = usage.get("completion_tokens") or 0
    choices = body.get("choices") or [{}]
    tok_s = generated / elapsed if elapsed else 0
    log(
        f"[vllm] model={model} elapsed={elapsed:.1f}s "
        f"prompt_tokens={prompt_tokens} generated={generated} ({tok_s:.1f} tok/s) "
        f"finish_reason={choices[0].get('finish_reason')}"
    )


def chat_payload(model: str, prompt: str, schema: dict, max_tokens: int, stream: bool = False) -> dict:
    """Shared request body for vLLM's OpenAI-compatible /v1/chat/completions.

    response_format pins the output to `schema` via guided decoding, which is
    what replaces Ollama's `format` field. enable_thinking must stay off for
    Qwen3: its <think> blocks are not valid under the schema, so leaving it on
    produces empty or malformed JSON rather than a reasoned answer.
    """
    return {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {
            "type": "json_schema",
            # No "strict": vLLM constrains generation from the schema either
            # way, and strict mode additionally demands additionalProperties:
            # false plus a complete `required` on every nested object, which
            # EXTRACTION_SCHEMA below deliberately does not have.
            "json_schema": {"name": "extraction", "schema": schema},
        },
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": stream,
        "chat_template_kwargs": {"enable_thinking": config.VLLM_ENABLE_THINKING},
    }


def vllm_chat_json(model: str, prompt: str, schema: dict) -> dict:
    url = f"{config.VLLM_HOST}/v1/chat/completions"
    payload = chat_payload(model, prompt, schema, config.VLLM_MAX_TOKENS)
    started = time.monotonic()
    try:
        resp = requests.post(url, json=payload, timeout=config.VLLM_TIMEOUT)
    except requests.Timeout:
        # A timed-out call returns no stats at all, so record what we can about
        # the request that didn't come back.
        log(
            f"[vllm] TIMEOUT model={model} after={time.monotonic() - started:.1f}s "
            f"prompt_chars={len(prompt)}"
        )
        raise
    if not resp.ok:
        # vLLM explains a 4xx in the response body (context-length overruns,
        # schema rejections). raise_for_status() discards it, which left 41
        # rows stored as a bare "400 Client Error" with no cause -- so read it
        # first and fold it into the exception the worker records.
        detail = " ".join(resp.text[:500].split())
        raise requests.HTTPError(
            f"{resp.status_code} {resp.reason} for url: {url} -- {detail}",
            response=resp,
        )
    body = resp.json()
    log_call_stats(model, time.monotonic() - started, body)
    content = body["choices"][0]["message"]["content"]
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def classify_subcategory(event_summary: str, subject: str, subcategories: list) -> dict:
    schema = {
        "type": "object",
        "properties": {
            "الصنف_الفرعي": {"type": "string", "enum": subcategories},
            "نسبة_الثقة": {"type": "number", "minimum": 0, "maximum": 1},
        },
        "required": ["الصنف_الفرعي", "نسبة_الثقة"],
    }
    # نص الحدث/عنوان الحدث are placed first so this call shares an identical prompt
    # prefix with extract_details() for the same event, letting vLLM reuse the
    # KV-cache prefill across both calls instead of reprocessing the text twice.
    prompt = (
        f"نص الحدث:\n{event_summary}\n\n"
        f"عنوان الحدث: {subject}\n\n"
        "أنت محلل مختص في تصنيف بلاغات حوادث المرور.\n"
        "صنّف نص الحدث أعلاه ضمن إحدى الفئات الفرعية المتاحة فقط، واختر الأقرب دلاليًا لمضمون النص.\n"
        "اعتمد في اختيارك على \"نتيجة الحادث\" الفعلية (وجود إصابات بدنية، وفيات، حريق...) "
        "وليس على \"الأسباب المحتملة\" المذكورة عادة في نهاية النص (مثل وجود زيت أو مواد على "
        "الطريق) — هذه الأسباب لا تُصنَّف كحدث بيئي إلا إذا لم ينتج عنها حادث فعلي بمركبة.\n\n"
        "الفئات الفرعية المتاحة:\n" + "\n".join(f"- {c}" for c in subcategories) + "\n\n"
        "أعد فقط كائن JSON بالصنف الفرعي المختار (بنفس الصياغة الحرفية من القائمة أعلاه) ونسبة ثقة بين 0 و1."
    )
    return vllm_chat_json(config.CLASSIFICATION_MODEL, prompt, schema)


ROAD_TYPES = [
    "طرق وطنية",
    "طرق جهوية",
    "طرق محلية",
    "مسالك فلاحية",
    "طرق أخرى",
    "طرق صغرى غير مرقّمة",
]

# Matches the fixed party/road-user-type list used by the standard incident
# report template (see "توزيع الحوادث حسب الأطراف المتداخلة" section).
PARTY_TYPES = [
    "سيارة خفيفة",
    "شاحنة خفيفة",
    "شاحنة ثقيلة",
    "سيارة أجرة",
    "حافلة نقل",
    "قطار",
    "مترو خفيف",
    "جرار فلاحي",
    "آلة أشغال",
    "مترجل",
    "دراجة نارية",
    "دراجة عادية",
    "عربة مجرورة",
]

def load_accident_causes(path) -> list[str]:
    """One cause per line, official order; blank lines and a BOM are ignored."""
    with open(path, encoding="utf-8-sig") as f:
        return [line.strip() for line in f if line.strip()]


ACCIDENT_CAUSES = load_accident_causes(config.ACCIDENT_CAUSES_FILE)


def dedupe(values) -> list:
    """First occurrence of each item, order kept; non-lists become []."""
    if not isinstance(values, list):
        return []
    out = []
    for v in values:
        if v not in out:
            out.append(v)
    return out


def clean_parties(parties) -> dict:
    parties = dict(parties) if isinstance(parties, dict) else {}
    if "أنواع_الأطراف_المتورطة" in parties:
        parties["أنواع_الأطراف_المتورطة"] = dedupe(parties["أنواع_الأطراف_المتورطة"])
    return parties


def normalize_causes(values) -> list[str]:
    """Keep list causes only, first occurrence each. The schema has no
    uniqueItems (xgrammar support is uncertain), so duplicates are removed here."""
    if not isinstance(values, list):
        return []
    out: list[str] = []
    for v in values:
        if v in ACCIDENT_CAUSES and v not in out:
            out.append(v)
    return out


# All extraction fields in a single call/schema. This used to be split into one
# call per section to keep each grammar small (a combined schema was slow and,
# on a 1B model, unreliable) — but the regressions that caused were traced to
# specific bugs (الضحايا's schema, a missing parentage-naming rule), both fixed
# below independent of call count. One call halves round-trips vs. classify.
EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        # maxItems on every list: without it a looping model can repeat one item until
        # max_tokens, and the cut-off JSON fails to parse (seen live on campaign reports).
        "كلمات_مفتاحية": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "الموقع": {
            "type": "object",
            "properties": {
                "المنطقة": {"type": "string"},
                "المعتمدية": {"type": "string"},
                "العمادة": {"type": "string"},
            },
            "required": ["المنطقة", "المعتمدية", "العمادة"],
        },
        "الأطراف": {
            "type": "object",
            "properties": {
                "السائقون": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "الاسم": {"type": "string"},
                            "الرخصة": {"type": "string"},
                        },
                    },
                },
                "أنواع_الأطراف_المتورطة": {
                    "type": "array",
                    "items": {"type": "string", "enum": PARTY_TYPES},
                    "maxItems": len(PARTY_TYPES),
                },
            },
            "required": ["السائقون", "أنواع_الأطراف_المتورطة"],
        },
        "تفاصيل_الحادث": {
            "type": "object",
            "properties": {
                "نوع_الحادث": {"type": "string"},
                "عدد_المركبات": {"type": "integer", "minimum": 0, "maximum": 50},
                "عدد_الإصابات": {"type": "integer", "minimum": 0, "maximum": 200},
                "عدد_الوفيات": {"type": "integer", "minimum": 0, "maximum": 200},
                "حالة_الطريق": {"type": "string"},
                "نوع_الطريق": {"type": "string", "enum": ROAD_TYPES},
                "مواد_خطرة_متسربة": {"type": "boolean"},
            },
            "required": [
                "نوع_الحادث",
                "عدد_المركبات",
                "عدد_الإصابات",
                "عدد_الوفيات",
                "حالة_الطريق",
                "نوع_الطريق",
                "مواد_خطرة_متسربة",
            ],
        },
        # No "not stated" value on purpose: the model must stay within the list.
        "أسباب_الحادث": {
            "type": "array",
            "items": {"type": "string", "enum": ACCIDENT_CAUSES},
            "minItems": 1,
            "maxItems": 5,
        },
    },
    "required": ["كلمات_مفتاحية", "الموقع", "الأطراف", "تفاصيل_الحادث", "أسباب_الحادث"],
}

# Shared by the full extraction and app/backfill_causes.py so both ask the same way.
CAUSES_INSTRUCTIONS = (
    "- أسباب_الحادث: اختر فقط من قائمة الأسباب المتاحة في المخطط، ولا تكتب سببًا خارجها. "
    "خذ الأسباب مما يذكره النص، وعادة ما ترد في قسم \"الأسباب المحتملة\"، وطابق كل صياغة "
    "مع أقرب عنصر في القائمة (مثال: \"الإفراط في السرعة\" → \"السرعة\"، \"عدم ترك أولوية "
    "المرور\" → \"عدم احترام الأولوية\"). أدرج كل سبب مذكور دون تكرار نفس السبب. إن لم "
    "يذكر النص أي سبب صراحة، اختر سببًا واحدًا هو الأقرب من القائمة بحسب وصف الحادث. "
    "\"إهمال حدث\" يعني تقصير الولي أو المسؤول في رعاية قاصر (غالبًا طفل) أدى إلى تورطه في "
    "الحادث، مثل طفل ترك دون رقابة فقطع الطريق أو صدمته مركبة.\n\n"
)

_FIELD_INSTRUCTIONS = (
    "أنت محلل بيانات لأحداث المرور. استخرج الحقول التالية من النص أعلاه بدقة، دون اختلاق "
    "معلومات غير موجودة فيه:\n\n"
    "- كلمات_مفتاحية: 3 إلى 6 عبارات قصيرة (كلمة إلى 4 كلمات) تمثل كيانات أو مواضيع رئيسية "
    "في النص (مثال: نوع المركبة، سبب الحادث، الجهة المتدخلة)، وليست جملًا كاملة أو نسخًا من النص.\n\n"
    "- الموقع: استخرج ثلاثة مستويات منفصلة بالارتباط الحرفي بكلمتها الدالة في النص، ولا "
    "تخمّن قيمة لمستوى لم يُذكر صراحة:\n"
    "  - المنطقة: الاسم الوارد بعد كلمة \"حي\" أو \"منطقة\".\n"
    "  - المعتمدية: الاسم الوارد بعد كلمة \"معتمدية\" حرفيًا فقط.\n"
    "  - العمادة: الاسم الوارد بعد كلمة \"عمادة\" حرفيًا فقط — لا تضع فيها اسم الولاية أو "
    "المعتمدية أو المنطقة إن لم تَرِد كلمة \"عمادة\" ذاتها في النص.\n"
    "  لا تضع اسم الولاية (الوارد بعد كلمة \"ولاية\") في أي من هذه الحقول الثلاثة أبدًا. "
    "إن لم يُذكر أحد هذه المستويات صراحة أعد له القيمة \"غير مذكور\" بدل اختلاق قيمة أو "
    "إعادة استعمال قيمة حقل آخر. أعد اسم العلم فقط دون تكرار الكلمة الدالة عليه (مثال: أعد "
    "\"الحرايرية\" وليس \"معتمدية الحرايرية\")، ودون دمج عدة إشارات متفرقة في قيمة واحدة.\n\n"
    "- الأطراف: أدرج في \"السائقون\" فقط الأشخاص الذين كانوا يقودون/يقوم بالسياقة فعليًا وقت "
    "الحادث. لا تُدرج مالك المركبة كسائق إن لم يكن هو من يقودها، ولا تضع نصًا وصفيًا (مثل "
    "ملكية المركبة) في حقل \"الرخصة\" — اتركه فارغًا إن لم يرد رقم رخصة أو بطاقة تعريف صريح. "
    "تنبيه هام: عبارة \"ابن [اسم الأب] و المسماة [اسم الأم]\" (أو \"ابنة ...\") تصف نسب "
    "الشخص وليست شخصًا إضافيًا حاضرًا في الحادث — لا تُدرج اسم الأم أو الأب المذكورين بهذه "
    "الصيغة كسائق أو كطرف منفصل بأي حال. \"أنواع_الأطراف_المتورطة\" يجب أن تضم كل نوع طرف "
    "(مركبة أو مترجل) ورد ذكره فعليًا كطرف في الحادث، باختيار الأقرب دلاليًا من الفئات المتاحة "
    "في المخطط فقط (مثال: دراجة نارية اصطدمت بمترجل → [\"دراجة نارية\", \"مترجل\"]) — لا تكرر "
    "نفس النوع أكثر من مرة حتى لو تكرر ذكره، ولا تُدرج نوعًا غير مذكور صراحة أو ضمنيًا في النص.\n\n"
    "- تفاصيل_الحادث: \"حالة_الطريق\" تصف الحالة الفيزيائية لسطح الطريق وقت الحادث فقط (مثل: "
    "مبلل، جاف، متضرر، مظلم، وجود عوائق أو مواد منزلقة) — إن لم يرد أي وصف لحالة الطريق في "
    "النص أعد القيمة \"غير محدد\"، ولا تكرر فيها تصنيف نوع الطريق. أما \"نوع_الطريق\" فحدده "
    "باختيار الأقرب دلاليًا من الفئات المتاحة في المخطط (طرق وطنية/جهوية/محلية/مسالك "
    "فلاحية/طرق أخرى/طرق صغرى غير مرقّمة). \"عدد_الإصابات\" و\"عدد_الوفيات\" يجب أن يكونا "
    "دقيقين: إن ذُكر عددهما صراحة في قسم \"نتيجة الحادث\" استعمله كما هو حرفيًا. إن لم يُذكر "
    "رقم صريح، عُدّ فقط الأشخاص المذكورين بالاسم بصفتهم مصابين أو متوفين فعليًا في نتيجة "
    "الحادث — لا تحتسب السائقين غير المصابين، ولا الشهود، ولا الأب/الأم المذكورين ضمن نسب "
    "شخص آخر للتعريف بهويته. لا يُحتسب إلا البشر: نفوق الحيوانات (جمل، دابة، حمار، "
    "أبقار، أغنام...) أو إصابتها ليست وفاة ولا إصابة ولا تُضاف إلى أي من العددين.\n\n"
)

JSON_ONLY = "أعد النتيجة ككائن JSON مطابق للمخطط المطلوب فقط."

EXTRACTION_INSTRUCTIONS = _FIELD_INSTRUCTIONS + CAUSES_INSTRUCTIONS + JSON_ONLY


def build_extraction_prompt(event_summary: str, subject: str) -> str:
    # نص الحدث/عنوان الحدث come first, identical to classify_subcategory()'s prefix,
    # so vLLM can reuse the KV-cache prefill across both calls for this event.
    return (
        f"نص الحدث:\n{event_summary}\n\n"
        f"عنوان الحدث: {subject}\n\n"
        f"{EXTRACTION_INSTRUCTIONS}"
    )


def extract_details(event_summary: str, subject: str, reference: str = None) -> dict:
    log(f"[extract] reference={reference} model={config.EXTRACTION_MODEL}")
    prompt = build_extraction_prompt(event_summary, subject)
    return vllm_chat_json(config.EXTRACTION_MODEL, prompt, EXTRACTION_SCHEMA)


# ---------------------------------------------------------------------------
# Assembling the final record (schemaextractevent.txt)
# ---------------------------------------------------------------------------
def build_event_record(event: dict, subcategory: dict, extraction: dict) -> dict:
    return {
        "معرف_الحدث": event.get("reference"),
        "المصدر": event.get("source"),
        "الطوابع_الزمنية": {
            "وقت_الإنشاء": None,
            "وقت_التحديث": None,
            "وقت_الحدث": event.get("time"),
        },
        "التصنيف": {
            "الصنف_الرئيسي": config.CATEGORY,
            "الصنف_الفرعي": subcategory.get("الصنف_الفرعي"),
            "نسبة_الثقة": subcategory.get("نسبة_الثقة"),
        },
        "عنوان": event.get("subject"),  # kept as-is, not LLM-derived
        "كلمات_مفتاحية": dedupe(extraction.get("كلمات_مفتاحية", [])),
        "الموقع": {
            "العنوان": event.get("event_place"),  # kept as-is, not LLM-derived
            "المنطقة": extraction.get("الموقع", {}).get("المنطقة"),
            "المعتمدية": extraction.get("الموقع", {}).get("المعتمدية"),
            "العمادة": extraction.get("الموقع", {}).get("العمادة"),
        },
        "الأطراف": clean_parties(extraction.get("الأطراف", {})),
        "تفاصيل_الحادث": extraction.get("تفاصيل_الحادث", {}),
        "أسباب_الحادث": normalize_causes(extraction.get("أسباب_الحادث")),
        "النص_الأصلي": event.get("event_summary"),
    }


def process_event(event: dict, subcategories: list):
    summary = (event.get("event_summary") or "").strip()
    if not summary:
        log(f"[skip] reference={event.get('reference')} has empty event_summary")
        return None

    reference = event.get("reference")
    subject = event.get("subject") or ""
    log(f"[classify] reference={reference} model={config.CLASSIFICATION_MODEL}")
    subcategory = classify_subcategory(summary, subject, subcategories)

    extraction = extract_details(summary, subject, reference=reference)

    return build_event_record(event, subcategory, extraction)
