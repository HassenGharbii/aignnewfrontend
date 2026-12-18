"""Flattens a (ProcessedEvent, RawEvent) pair into the shape the dashboard
frontend's `RawEvent` TS interface expects (see src/api/types.ts).

severity/priority/event_status have no real source-of-truth field — الحالة/
التدقيق were deliberately dropped from the extraction pipeline earlier because
the model kept hallucinating them. These are computed deterministically here
from the two numeric fields that HAVE been reliable in every test
(عدد_الوفيات/عدد_الإصابات), rather than fabricated. event_status in particular
only reflects our own pipeline state (processed vs failed), not any real
legal/administrative case status, since the source feed doesn't expose one.
"""

import copy
import hashlib
import re

from . import governorates
from .person_details import person_details
from .same_accident import is_events_sub

PRIORITY_BY_SEVERITY = {"حرج": 1, "مرتفع": 2, "متوسط": 3, "منخفض": 4}


def compute_severity(facts: dict) -> str:
    deaths = facts.get("عدد_الوفيات") or 0
    injuries = facts.get("عدد_الإصابات") or 0
    hazardous = bool(facts.get("مواد_خطرة_متسربة"))
    if deaths > 0:
        return "حرج"
    if injuries >= 3 or hazardous:
        return "مرتفع"
    if injuries >= 1:
        return "متوسط"
    return "منخفض"


def compute_priority(severity: str) -> int:
    return PRIORITY_BY_SEVERITY.get(severity, 4)


def compute_event_status(processing_status: str) -> str:
    return "مغلق" if processing_status == "done" else "قيد المعالجة"


def event_summary_hash(event_summary: str | None) -> str:
    return hashlib.sha256((event_summary or "").encode("utf-8")).hexdigest()


def _sub_category(data: dict | None) -> str | None:
    return ((data or {}).get("التصنيف") or {}).get("الصنف_الفرعي")


def counted_deaths(data: dict | None) -> int:
    """Deaths this report adds to the dashboard. A road-event report (closure,
    protest, works...) mentions another report's death without being the
    accident, so it adds none."""
    if is_events_sub(_sub_category(data)):
        return 0
    return ((data or {}).get("تفاصيل_الحادث") or {}).get("عدد_الوفيات") or 0


def _shown_data(data: dict | None) -> dict:
    """The extraction as the dashboard shows it; stored data is never changed."""
    data = data or {}
    if not is_events_sub(_sub_category(data)) or not data.get("تفاصيل_الحادث"):
        return data
    shown = copy.deepcopy(data)
    shown["تفاصيل_الحادث"]["عدد_الوفيات"] = 0
    return shown


def to_dashboard_event(processed, raw) -> dict:
    data = _shown_data(processed.data)
    location = data.get("الموقع") or {}
    facts = data.get("تفاصيل_الحادث") or {}
    classification = data.get("التصنيف") or {}

    region = governorates.match_governorate(
        location.get("المعتمدية"),
        location.get("العمادة"),
        location.get("المنطقة"),
        raw.event_place,
        raw.source,
        raw.target,
    ) or (location.get("المنطقة") or raw.event_place or "غير محدد")

    severity = compute_severity(facts)
    created_at = processed.created_at.isoformat() if processed.created_at else None
    updated_at = processed.updated_at.isoformat() if processed.updated_at else None

    return {
        "id": processed.id,
        "event_summary": raw.event_summary,
        "event_summary_hash": event_summary_hash(raw.event_summary),
        "event_time": raw.event_time,
        "source": raw.source,
        "target": raw.target,
        "category": classification.get("الصنف_الرئيسي"),
        "sub_category": classification.get("الصنف_الفرعي"),
        "event_title": data.get("عنوان") or raw.subject,
        "event_status": compute_event_status(processed.status),
        "severity": severity,
        "priority": compute_priority(severity),
        "region": region,
        "details": data,
        "created_at": created_at,
        "updated_at": updated_at,
        "classification_scores": {"نسبة_الثقة": classification.get("نسبة_الثقة")},
        "sub_category_score": classification.get("نسبة_الثقة"),
        # Normalized at write time (pipeline.normalize_causes); [] = not extracted yet.
        "causes": [c for c in (data.get("أسباب_الحادث") or []) if isinstance(c, str)],
    }


def with_group_injuries(row: dict, versions: list[dict]) -> dict:
    """The event's injured count once its other reports are taken into account.
    A follow-up often reports only the death («وفاة أحد المصابين») without
    restating the injured: deaths stay the main (latest) report's, injured =
    the group's highest count minus the deaths added since, never below what
    the main report itself states. Returns a new row; `row` is not changed."""
    facts = (row.get("details") or {}).get("تفاصيل_الحادث")
    injured_before = [v.get("injuries") or 0 for v in versions]
    if not facts or not injured_before:
        return row
    dead = facts.get("عدد_الوفيات") or 0
    injured = facts.get("عدد_الإصابات") or 0
    new_dead = max(0, dead - max(v.get("deaths") or 0 for v in versions))
    shown_injured = max(injured, max([injured, *injured_before]) - new_dead)
    if shown_injured == injured:
        return row
    shown = copy.deepcopy(row)
    shown_facts = shown["details"]["تفاصيل_الحادث"]
    shown_facts["عدد_الإصابات"] = shown_injured
    shown["severity"] = compute_severity(shown_facts)
    shown["priority"] = compute_priority(shown["severity"])
    return shown


CASUALTY_SUB_CATEGORIES = ("حوادث المرور الناتجة عنها أضرار بدنية جرائم الجولان", "حادث مرور والفرار")


def counts_as_accident(row: dict) -> bool:
    """A bodily-injury or hit-and-run report with no dead and no injured is not
    an accident to count: checkpoint escapes, inspections, wanted vehicles
    found... A report whose extraction has no accident facts is kept."""
    if (row.get("sub_category") or "").strip() not in CASUALTY_SUB_CATEGORIES:
        return True
    facts = (row.get("details") or {}).get("تفاصيل_الحادث")
    if not facts:
        return True
    return (facts.get("عدد_الوفيات") or 0) > 0 or (facts.get("عدد_الإصابات") or 0) > 0


def with_group_time(row: dict, versions: list[dict]) -> dict:
    """Date the event by its group's first report: a follow-up sent next month
    must not move the accident into that month. Sets event_time and the
    dashboard's details.الطوابع_الزمنية.وقت_الحدث; the counted report's own
    time stays in last_report_time. Returns a new row; `row` is not changed."""
    own = row.get("event_time")
    times = [t for t in [own, *(v.get("event_time") for v in versions)] if t]
    first = min(times) if times else own
    shown = {**row, "last_report_time": own}
    if first == own:
        return shown
    shown = copy.deepcopy(shown)
    shown["event_time"] = first
    if isinstance(shown.get("details"), dict):
        shown["details"].setdefault("الطوابع_الزمنية", {})["وقت_الحدث"] = first
    return shown


def to_version(processed, raw) -> dict:
    """An earlier/other report of the same event, for the event's history."""
    facts = (processed.data or {}).get("تفاصيل_الحادث") or {}
    return {
        "reference": raw.reference,
        "event_time": raw.event_time,
        "source": raw.source,
        "deaths": counted_deaths(processed.data) if facts else None,
        "injuries": facts.get("عدد_الإصابات"),
    }


def extract_people(processed, row: dict) -> list[dict]:
    """Real fields only: name + license from the LLM, plus CIN, license,
    gender, age and occupation read verbatim from the report text (see
    person_details). Nothing is inferred: risk_level/criminal_record and any
    detail the report doesn't state stay empty — fabricating them for real,
    named individuals in real incident reports would be irresponsible."""
    data = processed.data or {}
    drivers = ((data.get("الأطراف") or {}).get("السائقون")) or []
    people = []
    for d in drivers:
        name = (d.get("الاسم") or "").strip()
        llm_id = (d.get("الرخصة") or "").strip()
        if not name and not llm_id:
            continue
        # The LLM's single "الرخصة" field holds either a license or a CIN
        # (8 digits); prefer what the report text states explicitly.
        details = person_details(row["event_summary"], name, row["event_time"])
        llm_is_cin = bool(re.fullmatch(r"\d{8}", llm_id))
        people.append({
            "name": name,
            "cin": details["cin"] or (llm_id if llm_is_cin else ""),
            "license": details["license"] or (llm_id if llm_id and not llm_is_cin else None),
            "gender": details["gender"],
            "age_range": details["age_range"],
            "occupation": details["occupation"],
            "record": {
                "record_id": processed.id,
                "created_at": row["created_at"],
                "event_category": row["category"],
                "event_sub_category": row["sub_category"],
                "event_region": row["region"],
                "event_severity": row["severity"],
                "event_title": row["event_title"],
                "event_summary": row["event_summary"],
                "event_datetime": row["event_time"],
                "event_location": (data.get("الموقع") or {}).get("العنوان"),
                "source_text": row["event_summary"],
                "person_status": None,
                "legal_state": None,
                "risk_level": None,
                "role_detail": "سائق",
                "injury_type": None,
            },
        })
    return people
