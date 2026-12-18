"""Source audit, duplicates: pairs of reports that describe the same accident, found
with the audit's own rules (deliberately not app.grouping, which would only agree
with itself), then compared with our groups. Read-only."""

import re
from collections import defaultdict
from datetime import datetime, timedelta
from itertools import combinations

CIN_WINDOW = timedelta(hours=48)
NOT_NUMBERED = "000000"

_DIACRITICS = re.compile("[\u064b-\u0652\u0640]")
_SPACES = re.compile(r"\s+")
# A CIN only after its label: bare 8 digits are often phone numbers.
_CIN = re.compile(
    r"(?:ب\s*\.?\s*ت\s*\.?\s*و|بطاقة\s+(?:ال)?تعريف(?:\s+(?:ال)?وطنية)?)"
    r"\s*\.?\s*(?:عدد|رقم)?\s*:?\s*(?<!\d)(\d{8})(?!\d)"
)
# «تبعا للإعلام/لاعلامنا/للإشعار الفوري عدد NNNNNN»: a citation word, «عدد», six digits.
_CITATION = re.compile(r"[اإأ](?:علام|شعار)\S*(?:\s+\S+){0,3}?\s+عدد\s*:?\s*(\d{6})(?!\d)")


def normalize(text: str | None) -> str:
    return _SPACES.sub(" ", _DIACRITICS.sub("", text or "")).strip()


def find_cins(text: str | None) -> set[str]:
    return set(_CIN.findall(normalize(text)))


def find_citations(text: str | None) -> set[str]:
    return {n for n in _CITATION.findall(normalize(text)) if n != NOT_NUMBERED}


def _central(reference: str) -> str | None:
    parts = reference.split("-")
    return parts[2] if len(parts) == 3 and parts[2] != NOT_NUMBERED else None


def _time(report: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(report.get("time") or "")
    except ValueError:
        return None


def duplicate_pairs(reports: dict[str, dict]) -> list[dict]:
    """reference -> {event_summary, time}  =>  [{a, b, signals}], a < b, sorted.
    Signals: same_text (identical after normalize), same_cin (labelled CIN in
    both, times within 48h), citation (one cites the other's central number)."""
    found: dict[tuple[str, str], list[str]] = defaultdict(list)

    def add(x, y, signal):
        key = (x, y) if x < y else (y, x)
        if x != y and signal not in found[key]:
            found[key].append(signal)

    by_text = defaultdict(list)
    by_cin = defaultdict(list)
    by_number = {}
    for ref, report in reports.items():
        text = normalize(report.get("event_summary"))
        if text:
            by_text[text].append(ref)
        for cin in find_cins(text):
            by_cin[cin].append(ref)
        number = _central(ref)
        if number:
            by_number[number] = ref

    for refs in by_text.values():
        for x, y in combinations(sorted(refs), 2):
            add(x, y, "same_text")
    for refs in by_cin.values():
        for x, y in combinations(sorted(refs), 2):
            tx, ty = _time(reports[x]), _time(reports[y])
            if tx and ty and abs(tx - ty) <= CIN_WINDOW:
                add(x, y, "same_cin")
    for ref, report in reports.items():
        for number in find_citations(report.get("event_summary")):
            cited = by_number.get(number)
            if cited:
                add(cited, ref, "citation")

    order = ("same_text", "same_cin", "citation")
    return [
        {"a": a, "b": b, "signals": sorted(signals, key=order.index)}
        for (a, b), signals in sorted(found.items())
    ]


def compare_with_groups(pairs: list[dict], groups: dict[str, str | None]) -> dict[str, list]:
    """groups: reference -> our group_ref (None or absent = not processed).
    missed: a duplicate pair we keep in different groups (counted twice);
    agreed: same group; merged_without_signal: a member of one of our groups of
    two or more that no audit signal links to any other member."""
    out = {"missed": [], "agreed": [], "merged_without_signal": []}
    linked = set()
    for pair in pairs:
        ga, gb = groups.get(pair["a"]), groups.get(pair["b"])
        if ga and ga == gb:
            out["agreed"].append(pair)
            linked.update((pair["a"], pair["b"]))
        else:
            out["missed"].append(pair)
    members = defaultdict(list)
    for ref, group in groups.items():
        if group:
            members[group].append(ref)
    for group, refs in sorted(members.items()):
        if len(refs) < 2:
            continue
        for ref in sorted(refs):
            if ref not in linked:
                out["merged_without_signal"].append({"group_ref": group, "reference": ref})
    return out
