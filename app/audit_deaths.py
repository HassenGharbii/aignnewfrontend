"""Check the dashboard's death count: one row per counted traffic report with at
least one death, with clues about why it may be wrong. Read-only.

Clues per report:
- death_word_in_text False: no death word in the text -> likely extraction error;
- cites: it cites an earlier report's number -> likely a follow-up counted twice;
- cin_in_other_dead_report: same labelled CIN as another counted death -> likely
  the same death counted twice;
- dead per report and sub_category: one large number or a non-accident type.

Run with:
    python -m app.audit_deaths --start 2026-11-01T00:00:00 --end 2026-12-01T00:00:00
    python -m app.audit_deaths ... --out /tmp/deaths_nov.csv
"""

import csv
import re
from collections import Counter

from .audit_dupes import find_cins, find_citations
from .serialize import counted_deaths

DEATH_WORDS = re.compile(r"توفي|توفى|وفاة|وفا[هة]|هلك|هلاك|جثة|جثمان|حتفه|حتفها|فارق الحياة|لفظ أنفاسه")


def death_rows(pairs, start: str, end: str | None, region_of) -> list[dict]:
    """pairs: (processed, raw) of the reports the dashboard counts;
    region_of(processed, raw) -> region shown on the dashboard."""
    rows = []
    for processed, raw in pairs:
        when = raw.event_time or ""
        if not when or when < start or (end and when >= end):
            continue
        data = processed.data or {}
        facts = data.get("تفاصيل_الحادث") or {}
        dead = counted_deaths(data)  # 0 for road-event reports, as on the dashboard
        if not dead:
            continue
        text = raw.event_summary or ""
        rows.append({
            "reference": raw.reference,
            "time": when,
            "region": region_of(processed, raw),
            "dead": dead,
            "injured": facts.get("عدد_الإصابات") or 0,
            "sub_category": (data.get("التصنيف") or {}).get("الصنف_الفرعي"),
            "death_word_in_text": bool(DEATH_WORDS.search(text)),
            "cites": " ".join(sorted(find_citations(text))),
            "cins": " ".join(sorted(find_cins(text))),
            "group_ref": processed.group_ref,
            "text": text[:400].replace("\n", " "),
        })
    seen = Counter(c for row in rows for c in row["cins"].split())
    for row in rows:
        row["cin_in_other_dead_report"] = any(seen[c] > 1 for c in row["cins"].split())
    rows.sort(key=lambda r: r["time"])
    return rows


def main(argv: list[str] | None = None) -> int:
    import argparse

    from . import config, crud
    from .db import SessionLocal
    from .serialize import to_dashboard_event

    parser = argparse.ArgumentParser(prog="python -m app.audit_deaths", description=__doc__.splitlines()[0])
    parser.add_argument("--start", required=True, help="ISO datetime, event time >=")
    parser.add_argument("--end", default=None, help="ISO datetime, event time <")
    parser.add_argument("--out", default="/tmp/deaths.csv", help="CSV file to write")
    args = parser.parse_args(argv)

    db = SessionLocal()
    try:
        pairs = crud.list_done_with_raw(db, config.CATEGORY)
        rows = death_rows(pairs, args.start, args.end,
                          region_of=lambda p, r: to_dashboard_event(p, r)["region"])
    finally:
        db.rollback()
        db.close()

    if rows:
        with open(args.out, "w", newline="", encoding="utf-8-sig") as fh:  # BOM: Excel shows Arabic
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    print(f"Period: {args.start} -> {args.end or 'now'}")
    print(f"Counted reports with deaths: {len(rows)} | total dead: {sum(r['dead'] for r in rows)}")
    print(f"No death word in the text (likely extraction error): {sum(not r['death_word_in_text'] for r in rows)}")
    print(f"Cite an earlier report (likely follow-up): {sum(bool(r['cites']) for r in rows)}")
    print(f"Share a CIN with another dead report (likely duplicate): {sum(r['cin_in_other_dead_report'] for r in rows)}")
    print(f"Dead per report: {dict(sorted(Counter(r['dead'] for r in rows).items()))}")
    print(f"By sub_category: {Counter(r['sub_category'] for r in rows).most_common()}")
    print(f"CSV: {args.out}" if rows else "No report with deaths in this period; no CSV written.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
