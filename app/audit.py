"""Compare our numbers with the source's approved reports, and look for duplicates.

Read-only: it changes nothing in the database or at the source. The source's
approved reports (actor SOC_Manager, the rows of
`SELECT * FROM flashs_fires WHERE actor='SOC_Manager'`) are fetched from
/approved_events?soc_manager=true and followed through our pipeline per day:
stored, approved here, processed, traffic, counted on the dashboard. Duplicates
are found with the audit's own rules (app.audit_dupes), not app.grouping.

--start/--end select reports by event time. The 48h before --start are also
fetched, only so a copy re-sent across the boundary is still paired; they are
never counted.

Output: a summary on the console and one CSV per check in --out.

Run with:
    python -m app.audit --start 2026-11-20T00:00:00 --end 2026-11-21T00:00:00
    python -m app.audit                      # START_DATE to now (~50k rows, slow)
    python -m app.audit --out /tmp/audit     # choose the CSV folder
"""

import csv
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from . import config
from .audit_dupes import compare_with_groups, duplicate_pairs
from .audit_source import day_of, fetch_approved, funnel, gaps, latest_by_reference, repeated_references
from .serialize import counted_deaths

MARGIN = timedelta(hours=48)


def dashboard_totals(main_rows: list[dict]) -> dict:
    """main_rows: the reports the dashboard counts, {event_time, region, data}."""
    by_day: dict[str, dict] = defaultdict(lambda: {"events": 0, "dead": 0, "injured": 0})
    by_region: dict[str, int] = defaultdict(int)
    totals = {"events": 0, "dead": 0, "injured": 0}
    for row in main_rows:
        facts = (row.get("data") or {}).get("تفاصيل_الحادث") or {}
        dead = counted_deaths(row.get("data"))
        injured = facts.get("عدد_الإصابات") or 0
        for bucket in (by_day[day_of(row.get("event_time"))], totals):
            bucket["events"] += 1
            bucket["dead"] += dead
            bucket["injured"] += injured
        by_region[row.get("region") or "غير محدد"] += 1
    return {**totals, "by_day": dict(sorted(by_day.items())), "by_region": dict(sorted(by_region.items()))}


def distinct_accidents(references: list[str], pairs: list[dict]) -> int:
    """How many accidents `references` describe once duplicate pairs are joined
    (chains included, also through references outside the list)."""
    parent: dict[str, str] = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for pair in pairs:
        parent[find(pair["a"])] = find(pair["b"])
    return len({find(ref) for ref in references})


def _write_csv(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    if fields is None:
        fields = []
        for row in rows:
            fields.extend(k for k in row if k not in fields)
        fields = fields or ["reference"]
    with path.open("w", newline="", encoding="utf-8-sig") as fh:  # BOM: Excel shows Arabic
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _pair_rows(pairs: list[dict]) -> list[dict]:
    return [{"a": p["a"], "b": p["b"], "signals": "+".join(p["signals"])} for p in pairs]


def run_audit(start: str, end: str | None, out_dir: Path, *, fetch, ours_for, main_rows) -> dict:
    """fetch(start, end) -> source rows; ours_for(references) -> reference -> what we
    hold (see audit_source.funnel), plus every approved report here in the period;
    main_rows() -> the rows the dashboard counts in the period."""
    margin_start = (datetime.fromisoformat(start) - MARGIN).isoformat()
    rows = fetch(margin_start, end)  # first: a source failure leaves no files behind

    in_period = [r for r in rows if not r.get("time") or r["time"] >= start]
    latest_all = latest_by_reference(rows)
    latest_period = latest_by_reference(in_period)
    margin_only = set(latest_all) - set(latest_period)

    ours = ours_for(sorted(latest_all))
    ours_period = {ref: item for ref, item in ours.items() if ref not in margin_only}

    pairs = [
        p for p in duplicate_pairs(latest_all)
        if p["a"] in latest_period or p["b"] in latest_period
    ]
    groups = {
        ref: item.get("group_ref") if item["approved"] and item["status"] == "done" else None
        for ref, item in ours.items()
    }
    duplicates = compare_with_groups(pairs, groups)
    duplicates["merged_without_signal"] = [
        m for m in duplicates["merged_without_signal"] if m["reference"] not in margin_only
    ]

    counted_refs = [
        ref for ref, item in ours_period.items()
        if item["approved"] and item["status"] == "done" and item["category"] == config.CATEGORY
    ]
    summary = {
        "start": start,
        "end": end,
        "funnel": funnel(in_period, ours_period),
        "gaps": gaps(in_period, ours_period),
        "repeated_references": repeated_references(in_period),
        "duplicates": duplicates,
        "totals": dashboard_totals(main_rows()),
        "distinct_accidents": distinct_accidents(counted_refs, pairs),
        "out_dir": str(out_dir),
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    funnel_fields = ["day", *next(iter(summary["funnel"].values()), {}).keys()] if summary["funnel"] else ["day"]
    _write_csv(out_dir / "funnel_by_day.csv",
               [{"day": d, **counts} for d, counts in summary["funnel"].items()], funnel_fields)
    _write_csv(out_dir / "repeated_references.csv", summary["repeated_references"],
               ["reference", "count", "distinct_texts"])
    for kind, items in summary["gaps"].items():
        _write_csv(out_dir / f"{kind}.csv", items)
    _write_csv(out_dir / "duplicates_missed.csv", _pair_rows(duplicates["missed"]), ["a", "b", "signals"])
    _write_csv(out_dir / "duplicates_agreed.csv", _pair_rows(duplicates["agreed"]), ["a", "b", "signals"])
    _write_csv(out_dir / "merged_without_signal.csv", duplicates["merged_without_signal"],
               ["group_ref", "reference"])
    totals = summary["totals"]
    _write_csv(out_dir / "totals_by_day.csv",
               [{"day": d, **v} for d, v in totals["by_day"].items()], ["day", "events", "dead", "injured"])
    _write_csv(out_dir / "totals_by_region.csv",
               [{"region": r, "events": n} for r, n in totals["by_region"].items()], ["region", "events"])
    return summary


def _print_summary(summary: dict) -> None:
    f = summary["funnel"].values()
    total = {k: sum(d[k] for d in f) for k in next(iter(summary["funnel"].values()), {})}
    dup = summary["duplicates"]
    t = summary["totals"]
    print(f"Period: {summary['start']} -> {summary['end'] or 'now'}")
    print("Source -> dashboard: " + ", ".join(f"{k}={v}" for k, v in total.items()))
    print(f"References listed more than once at the source: {len(summary['repeated_references'])}")
    for kind, items in summary["gaps"].items():
        print(f"  {kind}: {len(items)}")
    print(f"Duplicates: missed={len(dup['missed'])} agreed={len(dup['agreed'])} "
          f"merged_without_signal={len(dup['merged_without_signal'])}")
    print(f"Dashboard events={t['events']} dead={t['dead']} injured={t['injured']} | "
          f"distinct accidents by the audit's rules={summary['distinct_accidents']}")
    print(f"CSV files: {summary['out_dir']}")


def main(argv: list[str] | None = None) -> int:
    import argparse

    import requests

    from .audit_db import load_main_rows, load_ours
    from .db import SessionLocal

    parser = argparse.ArgumentParser(prog="python -m app.audit", description=__doc__.splitlines()[0])
    parser.add_argument("--start", default=config.DEFAULT_START_DATE, help="ISO datetime, event time >=")
    parser.add_argument("--end", default=None, help="ISO datetime, event time <  (default: now)")
    parser.add_argument("--out", default=None, help="folder for the CSVs (default: audit_<timestamp>)")
    args = parser.parse_args(argv)
    out_dir = Path(args.out or f"audit_{datetime.now():%Y%m%d_%H%M%S}")

    db = SessionLocal()
    try:
        summary = run_audit(
            args.start, args.end, out_dir,
            fetch=lambda s, e: fetch_approved(s, e),
            ours_for=lambda refs: load_ours(db, refs, args.start, args.end),
            main_rows=lambda: load_main_rows(db, args.start, args.end),
        )
    except requests.RequestException as exc:
        print(f"Source request failed, no report written: {exc}")
        return 1
    finally:
        db.rollback()  # read-only: never leave anything to commit
        db.close()
    _print_summary(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
