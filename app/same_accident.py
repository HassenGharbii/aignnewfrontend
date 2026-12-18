"""Two more ways to tell that two reports describe the same accident (used by
app/grouping.py). Checked against the November 2026 reports (app.audit_deaths):

- cin: the same labelled CIN (ب.ت.و / بطاقة تعريف) in both, sent at most 30 days
  apart, AND both texts mention a common accident date. 30 days lets a follow-up
  join its accident (an injured person who dies two weeks later). The date check
  keeps apart two accidents of the same person; only dates from the 30 days up to
  one day after a report count, so birth and ID-card dates don't. A CIN that
  links reports about 3 or more different accident dates is ignored: it is
  probably an officer's or a tow-truck driver's, not a victim's.
- citation: «تبعا لاعلامنا (عدد) NNNN»: four digits = the unit counter (2nd part
  of the reference) of the same unit's (1st part) earlier report, at most 60
  days before. Numbers 1900-2099 count only right after «عدد», since they are
  usually years («مولود سنة 1957»). Six-digit central numbers are the existing
  rule in grouping.py.

Reports in the road-events sub-category (road closures, protests, works...)
take part in neither rule: they mention an accident without being it.
"""

import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from itertools import combinations

EVENTS_SUB_PREFIX = "أحداث تؤثر على سلامة حركة المرور"
CIN_MAX_APART = timedelta(days=30)
CIN_MAX_ACCIDENT_DATES = 3  # this many different accident dates: not a victim's CIN
DATE_LOOKBACK = timedelta(days=30)
DATE_LOOKAHEAD = timedelta(days=1)
CITATION_MAX_BACK = timedelta(days=60)

_DIACRITICS = re.compile("[\u064b-\u0652\u0640]")
_SEP = r"\s*[/\-.]\s*"
_DMY = re.compile(rf"(?<!\d)(\d{{1,2}}){_SEP}(\d{{1,2}}){_SEP}(\d{{4}})(?!\d)")
_YMD = re.compile(rf"(?<!\d)(\d{{4}}){_SEP}(\d{{1,2}}){_SEP}(\d{{1,2}})(?!\d)")
_CIN = re.compile(
    r"(?:ب\s*\.?\s*ت\s*\.?\s*و|بطاقة\s+(?:ال)?تعريف(?:\s+(?:ال)?وطنية)?)"
    r"\s*\.?\s*(?:عدد|رقم)?\s*:?\s*(?<!\d)(\d{8})(?!\d)"
)
# A citation word, up to three words without digits, optional «عدد», four digits.
_CITATION4 = re.compile(
    r"[اإأ](?:علام|شعار)\S*(?:\s+[^\s\d]+){0,3}?\s+(?:(عدد)\s*:?\s*)?(?<!\d)(\d{4})(?!\d)"
)


def _year_like(number: str) -> bool:
    return 1900 <= int(number) <= 2099


def _clean(text: str | None) -> str:
    return _DIACRITICS.sub("", text or "")


def _parse_time(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def is_events_sub(sub_category: str | None) -> bool:
    return bool(sub_category) and sub_category.strip().startswith(EVENTS_SUB_PREFIX)


def accident_dates(text: str | None, report_time: str | None) -> set[date]:
    when = _parse_time(report_time)
    if when is None or not text:
        return set()
    low, high = (when - DATE_LOOKBACK).date(), (when + DATE_LOOKAHEAD).date()
    found = set()
    cleaned = _clean(text)
    candidates = [(int(y), int(m), int(d)) for d, m, y in _DMY.findall(cleaned)]
    candidates += [(int(y), int(m), int(d)) for y, m, d in _YMD.findall(cleaned)]
    for y, m, d in candidates:
        try:
            day = date(y, m, d)
        except ValueError:
            continue
        if low <= day <= high:
            found.add(day)
    return found


def labelled_cins(text: str | None) -> set[str]:
    return set(_CIN.findall(_clean(text)))


def cited_counters(text: str | None) -> set[str]:
    return {number for adad, number in _CITATION4.findall(_clean(text)) if adad or not _year_like(number)}


def _unit_and_counter(reference: str) -> tuple[str, str] | None:
    parts = reference.split("-")
    return (parts[0], parts[1]) if len(parts) == 3 else None


def new_links(reports: list[dict]) -> list[dict]:
    """reports: {reference, event_time, text, category, sub_category}.
    Returns [{a, b, rule, detail}], a < b, sorted; one entry per pair and rule."""
    usable = [r for r in reports if not is_events_sub(r.get("sub_category"))]
    info = {}
    for r in usable:
        info[r["reference"]] = {
            "time": _parse_time(r.get("event_time")),
            "dates": accident_dates(r.get("text"), r.get("event_time")),
            "category": r.get("category"),
        }
    links: dict[tuple[str, str, str], str] = {}

    def add(x, y, rule, detail):
        a, b = sorted((x, y))
        links.setdefault((a, b, rule), detail)

    by_cin = defaultdict(list)
    for r in usable:
        for cin in labelled_cins(r.get("text")):
            by_cin[(r.get("category"), cin)].append(r["reference"])
    for (_category, cin), refs in by_cin.items():
        pairs = []
        for x, y in combinations(sorted(set(refs)), 2):
            tx, ty = info[x]["time"], info[y]["time"]
            if tx is None or ty is None or abs(tx - ty) > CIN_MAX_APART:
                continue
            shared = info[x]["dates"] & info[y]["dates"]
            if shared:
                pairs.append((x, y, min(shared)))
        if len({day for _x, _y, day in pairs}) >= CIN_MAX_ACCIDENT_DATES:
            continue
        for x, y, day in pairs:
            add(x, y, "cin", f"{cin} {day.isoformat()}")

    by_counter = defaultdict(list)
    for r in usable:
        key = _unit_and_counter(r["reference"])
        if key:
            by_counter[key].append(r["reference"])
    for r in usable:
        key = _unit_and_counter(r["reference"])
        when = info[r["reference"]]["time"]
        if key is None or when is None:
            continue
        for number in cited_counters(r.get("text")):
            targets = by_counter.get((key[0], number), [])
            if len(targets) != 1 or targets[0] == r["reference"]:
                continue
            target = targets[0]
            t_info = info[target]
            if t_info["category"] != info[r["reference"]]["category"] or t_info["time"] is None:
                continue
            if t_info["time"] < when and when - t_info["time"] <= CITATION_MAX_BACK:
                add(target, r["reference"], "citation", number)

    return [
        {"a": a, "b": b, "rule": rule, "detail": detail}
        for (a, b, rule), detail in sorted(links.items())
    ]
