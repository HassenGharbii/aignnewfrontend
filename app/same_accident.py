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
- plate: the same vehicle plate («8066 تونس 184», «270291 ن ت», foreign or
  administrative «16843 - 25») and person: the same name + birth date («منتصر
  بن حامد بنعلية مولود في 15/11/1995», last two name words): the same checks as
  cin (30 days, a common accident date, ignored on 3+ accident dates).
- road: the same road number and kilometre («المحلية رقم 760 كلم 37»), sent at
  most 2 days apart, with a common accident date.
  These three apply to traffic reports only (config.CATEGORY): elsewhere a shared
  plate or person means the same trip or case, not the same accident (tourist
  convoys followed from one governorate to the next).

Reports in the road-events sub-category (road closures, protests, works...)
take part in neither rule: they mention an accident without being it.
"""

import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from itertools import combinations

from . import config

EVENTS_SUB_PREFIX = "أحداث تؤثر على سلامة حركة المرور"
CIN_MAX_APART = timedelta(days=30)
CIN_MAX_ACCIDENT_DATES = 3  # this many different accident dates: not a victim's CIN
DATE_LOOKBACK = timedelta(days=30)
DATE_LOOKAHEAD = timedelta(days=1)
CITATION_MAX_BACK = timedelta(days=60)
ROAD_MAX_APART = timedelta(days=2)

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


_AR = "\u0621-\u064a"
_PLATE_TN = re.compile(r"(?<!\d)(\d{1,4})\s*تونس\s*(\d{1,4})(?!\d)")
_PLATE_NT = re.compile(rf"(?<!\d)(\d{{5,6}})\s*ن\s*\.?\s*ت(?![{_AR}])")
_PLATE_NT_FIRST = re.compile(rf"(?<![{_AR}])ن\s*\.?\s*ت\s*\.?\s*(\d{{5,6}})(?!\d)")
_PLATE_DASH = re.compile(r"(?<![\d\-])(\d{5,7})\s*-\s*(\d{2})(?![\d\-])")
_PLATE_DASH_FIRST = re.compile(r"(?<![\d\-])(\d{2})\s*-\s*(\d{5,7})(?![\d\-])")
_NOT_NAME = rf"(?!(?:تونسية?|الجنسية)(?![{_AR}]))"
_BORN = (
    rf"(?<![{_AR}]){_NOT_NAME}([{_AR}]+)\s+{_NOT_NAME}([{_AR}]+)\s+"
    rf"(?:(?:تونسية?|الجنسية)\s+)*مولودة?\s*(?:في|بتاريخ)?\s*:?\s*"
)
_BORN_DMY = re.compile(_BORN + rf"(\d{{1,2}}){_SEP}(\d{{1,2}}){_SEP}(\d{{4}})(?!\d)")
_BORN_YMD = re.compile(_BORN + rf"(\d{{4}}){_SEP}(\d{{1,2}}){_SEP}(\d{{1,2}})(?!\d)")
_ROAD = re.compile(r"(وطنية|جهوية|محلية)\s*(?:رقم)?\s*:?\s*(\d{1,4})\s*(?:كلم|كم)\s*(\d{1,4})(?!\d)")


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


def vehicle_plates(text: str | None) -> set[str]:
    cleaned = _clean(text)
    found = {f"{a} تونس {b}" for a, b in _PLATE_TN.findall(cleaned)}
    found |= {f"{n} ن ت" for n in _PLATE_NT.findall(cleaned) + _PLATE_NT_FIRST.findall(cleaned)}
    found |= {f"{n}-{s}" for n, s in _PLATE_DASH.findall(cleaned)}
    found |= {f"{n}-{s}" for s, n in _PLATE_DASH_FIRST.findall(cleaned)}
    return found


def person_keys(text: str | None) -> set[str]:
    """«<last two name words> <birth date>» for each «... مولود في <date>»."""
    cleaned = re.sub("[\"'“”«»]", " ", _clean(text))
    found = set()
    matches = [(a, b, y, m, d) for a, b, d, m, y in _BORN_DMY.findall(cleaned)]
    matches += _BORN_YMD.findall(cleaned)
    for a, b, y, m, d in matches:
        try:
            born = date(int(y), int(m), int(d))
        except ValueError:
            continue
        found.add(f"{a} {b} {born.isoformat()}")
    return found


def road_points(text: str | None) -> set[str]:
    return {f"{kind} {int(road)} {int(km)}" for kind, road, km in _ROAD.findall(_clean(text))}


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

    def identity_links(keys_of, rule, max_apart, ignore_recurring, traffic_only=False):
        by_key = defaultdict(list)
        for r in usable:
            if traffic_only and r.get("category") != config.CATEGORY:
                continue
            for key in keys_of(r.get("text")):
                by_key[(r.get("category"), key)].append(r["reference"])
        for (_category, key), refs in by_key.items():
            pairs = []
            for x, y in combinations(sorted(set(refs)), 2):
                tx, ty = info[x]["time"], info[y]["time"]
                if tx is None or ty is None or abs(tx - ty) > max_apart:
                    continue
                shared = info[x]["dates"] & info[y]["dates"]
                if shared:
                    pairs.append((x, y, min(shared)))
            if ignore_recurring and len({day for _x, _y, day in pairs}) >= CIN_MAX_ACCIDENT_DATES:
                continue
            for x, y, day in pairs:
                add(x, y, rule, f"{key} {day.isoformat()}")

    identity_links(labelled_cins, "cin", CIN_MAX_APART, True)
    identity_links(vehicle_plates, "plate", CIN_MAX_APART, True, traffic_only=True)
    identity_links(person_keys, "person", CIN_MAX_APART, True, traffic_only=True)
    identity_links(road_points, "road", ROAD_MAX_APART, False, traffic_only=True)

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
