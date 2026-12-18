"""python -m app.audit_breakdown --start ... --end ...: per sub-category totals of
the traffic events the dashboard shows (one row per event, same numbers as the
dashboard), to compare with official figures. Reads only; changes nothing."""

from collections import defaultdict

FIELDS = ("events", "with_casualty", "dead", "injured", "vehicles")
UNCLASSIFIED = "غير مصنف"


def _in_period(event_time: str | None, start: str, end: str | None) -> bool:
    return bool(event_time) and event_time >= start and (not end or event_time < end)


def breakdown(rows: list[dict], start: str, end: str | None) -> list[tuple[str, dict]]:
    """rows: dashboard rows {event_time, sub_category, details}. Event time in
    [start, end). Sorted by number of events, most first."""
    totals: dict[str, dict] = defaultdict(lambda: dict.fromkeys(FIELDS, 0))
    for row in rows:
        if not _in_period(row.get("event_time"), start, end):
            continue
        facts = (row.get("details") or {}).get("تفاصيل_الحادث") or {}
        dead = facts.get("عدد_الوفيات") or 0
        injured = facts.get("عدد_الإصابات") or 0
        bucket = totals[row.get("sub_category") or UNCLASSIFIED]
        bucket["events"] += 1
        bucket["with_casualty"] += int(dead + injured > 0)
        bucket["dead"] += dead
        bucket["injured"] += injured
        bucket["vehicles"] += facts.get("عدد_المركبات") or 0
    return sorted(totals.items(), key=lambda item: (-item[1]["events"], item[0]))


def main(argv: list[str] | None = None) -> int:
    import argparse

    from . import config
    from .api import _dashboard_rows
    from .db import SessionLocal

    parser = argparse.ArgumentParser(prog="python -m app.audit_breakdown", description=__doc__.splitlines()[0])
    parser.add_argument("--start", required=True, help="ISO datetime, event time >=")
    parser.add_argument("--end", default=None, help="ISO datetime, event time <")
    args = parser.parse_args(argv)

    db = SessionLocal()
    try:
        result = breakdown(_dashboard_rows(db, config.CATEGORY), args.start, args.end)
    finally:
        db.rollback()
        db.close()

    print(f"Period: {args.start} -> {args.end or 'now'}")
    print("events  with_casualty  dead  injured  vehicles  sub_category")
    total = dict.fromkeys(FIELDS, 0)
    for sub, counts in result:
        print(f"{counts['events']:6}  {counts['with_casualty']:13}  {counts['dead']:4}  "
              f"{counts['injured']:7}  {counts['vehicles']:8}  {sub}")
        for field in FIELDS:
            total[field] += counts[field]
    print(f"{total['events']:6}  {total['with_casualty']:13}  {total['dead']:4}  "
          f"{total['injured']:7}  {total['vehicles']:8}  TOTAL")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
