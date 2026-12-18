"""python -m app.audit_casualties --start ... --end ...: one row per counted
bodily-injury or hit-and-run accident (as the dashboard shows it), with the clues
duplicates share: the same labelled CIN, the same plate, or the same delegation
within 3 hours as another accident. Writes a CSV; reads only, changes nothing."""

import csv
import re
from collections import defaultdict
from datetime import datetime, timedelta

from .same_accident import labelled_cins

SUB_CATEGORIES = ("حوادث المرور الناتجة عنها أضرار بدنية جرائم الجولان", "حادث مرور والفرار")
NEAR = timedelta(hours=3)
_PLATE = re.compile(r"(?<!\d)(\d{1,4})\s*تونس\s*(\d{1,4})(?!\d)")


def plates(text: str | None) -> set[str]:
    return {f"{a} تونس {b}" for a, b in _PLATE.findall(text or "")}


def _time(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def casualty_rows(events: list[dict], start: str, end: str | None) -> list[dict]:
    """events: dashboard rows plus reference and group_ref. Event time in [start, end)."""
    chosen = [
        e for e in events
        if (e.get("sub_category") or "").strip() in SUB_CATEGORIES
        and e.get("event_time") and e["event_time"] >= start and (not end or e["event_time"] < end)
    ]
    chosen.sort(key=lambda e: e["event_time"])
    rows = []
    for e in chosen:
        details = e.get("details") or {}
        facts = details.get("تفاصيل_الحادث") or {}
        place = details.get("الموقع") or {}
        text = e.get("event_summary") or ""
        rows.append({
            "reference": e["reference"],
            "group_ref": e.get("group_ref") or "",
            "time": e["event_time"],
            "region": e.get("region") or "",
            "area": place.get("المعتمدية") or place.get("المنطقة") or "",
            "sub_category": e["sub_category"].strip(),
            "dead": facts.get("عدد_الوفيات") or 0,
            "injured": facts.get("عدد_الإصابات") or 0,
            "vehicles": facts.get("عدد_المركبات") or 0,
            "reports": 1 + len(e.get("versions") or []),
            "cins": " ".join(sorted(labelled_cins(text))),
            "plates": " | ".join(sorted(plates(text))),
            "same_cin_as": "",
            "same_plate_as": "",
            "same_place_3h_as": "",
            "text": text[:400],
        })

    def mark(column: str, keys_of):
        index = defaultdict(list)
        for row in rows:
            for key in keys_of(row):
                index[key].append(row["reference"])
        for row in rows:
            others = sorted({ref for key in keys_of(row) for ref in index[key] if ref != row["reference"]})
            row[column] = " ".join(others)

    mark("same_cin_as", lambda r: r["cins"].split())
    mark("same_plate_as", lambda r: [p for p in r["plates"].split(" | ") if p])

    for row in rows:
        when = _time(row["time"])
        near = [
            other["reference"] for other in rows
            if other is not row and when and _time(other["time"])
            and other["region"] == row["region"] and other["area"] == row["area"] and row["area"]
            and abs(_time(other["time"]) - when) <= NEAR
        ]
        row["same_place_3h_as"] = " ".join(sorted(near))
    return rows


def main(argv: list[str] | None = None) -> int:
    import argparse

    from . import config, models
    from .api import _dashboard_rows
    from .db import SessionLocal

    parser = argparse.ArgumentParser(prog="python -m app.audit_casualties", description=__doc__.splitlines()[0])
    parser.add_argument("--start", required=True, help="ISO datetime, event time >=")
    parser.add_argument("--end", default=None, help="ISO datetime, event time <")
    parser.add_argument("--out", default="/tmp/casualties.csv", help="CSV file to write")
    args = parser.parse_args(argv)

    db = SessionLocal()
    try:
        refs = {
            pid: (reference, group_ref)
            for pid, reference, group_ref in db.query(
                models.ProcessedEvent.id, models.ProcessedEvent.reference, models.ProcessedEvent.group_ref
            ).filter(models.ProcessedEvent.is_main.is_(True))
        }
        events = []
        for row in _dashboard_rows(db, config.CATEGORY):
            reference, group_ref = refs.get(row["id"], (str(row["id"]), None))
            events.append({**row, "reference": reference, "group_ref": group_ref})
        rows = casualty_rows(events, args.start, args.end)
    finally:
        db.rollback()
        db.close()

    if rows:
        with open(args.out, "w", newline="", encoding="utf-8-sig") as fh:  # BOM: Excel shows Arabic
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    flagged = lambda col: sum(bool(r[col]) for r in rows)
    print(f"Period: {args.start} -> {args.end or 'now'}")
    print(f"Accidents: {len(rows)} | dead {sum(r['dead'] for r in rows)} | "
          f"injured {sum(r['injured'] for r in rows)} | vehicles {sum(r['vehicles'] for r in rows)}")
    print(f"Share a CIN with another accident: {flagged('same_cin_as')}")
    print(f"Share a plate with another accident: {flagged('same_plate_as')}")
    print(f"Same delegation within 3 hours as another accident: {flagged('same_place_3h_as')}")
    print(f"Any of the three: {sum(bool(r['same_cin_as'] or r['same_plate_as'] or r['same_place_3h_as']) for r in rows)}")
    print(f"CSV: {args.out}" if rows else "No accident in this period; no CSV written.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
