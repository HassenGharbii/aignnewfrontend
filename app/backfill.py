"""Re-extract stored reports with the model now configured, from a date on.

The worker's startup backfill (BACKFILL_ON_START) re-runs every report since
START_DATE, oldest first, one at a time, and handles no new report until it is
done: ~5 days for 63k reports on the 14B. This one is limited to a time range
and can send several reports to vLLM at once.

Picks approved reports with event_time in [--since, --until) whose stored
extraction came from a different model (or that were never processed).
Hand-edited reports are never touched. A report is saved with the current model
name as soon as it is done, so the command can be stopped and run again: it
continues where it left off. A failed re-extraction keeps the previous figures
and is picked up again on the next run. Grouping is redone once at the end.

The worker can keep running alongside: new reports it processes are already
extracted with the current model, so this skips them.

Run with:
    python -m app.backfill --since 2026-11-01T00:00:00 --dry-run      # count only
    python -m app.backfill --since 2026-11-01T00:00:00 --workers 4
"""

import argparse
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from sqlalchemy import or_

from . import config, models


def select_references(db, since: str, until: str | None, model: str) -> list[str]:
    """Approved reports in [since, until) not yet extracted by `model`, oldest first.
    event_time is the source's ISO string, so string order is time order."""
    R, P = models.RawEvent, models.ProcessedEvent
    query = (
        db.query(R.reference)
        .outerjoin(P, P.reference == R.reference)
        .filter(R.approved.is_(True))
        .filter(R.event_time >= since)
        .filter(or_(P.id.is_(None), P.is_edited.is_(False)))
        .filter(or_(P.id.is_(None), P.extraction_model.is_(None), P.extraction_model != model))
    )
    if until:
        query = query.filter(R.event_time < until)
    return [ref for (ref,) in query.order_by(R.event_time.asc(), R.id.asc())]


def run(
    references: list[str],
    process_one: Callable[[str], bool | None],
    workers: int = 1,
    log: Callable[[str], None] = print,
    every: int = 20,
) -> dict:
    """Call process_one on each reference, `workers` at a time. It returns True
    (classified), False (failed) or None (skipped). An exception counts as failed
    and does not stop the run. Logs progress every `every` reports."""
    counts = Counter()
    lock = threading.Lock()
    total = len(references)
    started = time.monotonic()

    def one(reference: str) -> None:
        try:
            outcome = process_one(reference)
        except Exception as exc:
            log(f"[backfill] reference={reference} error: {exc}")
            outcome = False
        key = {True: "classified", False: "failed"}.get(outcome, "skipped")
        with lock:
            counts[key] += 1
            done = sum(counts.values())
            if done % every == 0 or done == total:
                elapsed = time.monotonic() - started
                left = (total - done) * elapsed / done
                log(
                    f"[backfill] {done}/{total} classified={counts['classified']} failed={counts['failed']} "
                    f"skipped={counts['skipped']} ({elapsed / done:.1f}s/report, ~{left / 3600:.1f}h left)"
                )

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(one, references))
    return {"total": total, **{k: counts[k] for k in ("classified", "failed", "skipped")}}


def main(argv: list[str] | None = None) -> int:
    from .db import SessionLocal
    from .grouping import group_all
    from .worker import classify_row, load_categories, load_category_map, log

    parser = argparse.ArgumentParser(prog="python -m app.backfill", description=__doc__.splitlines()[0])
    parser.add_argument("--since", required=True, help="ISO datetime, event time >=, e.g. 2026-11-01T00:00:00")
    parser.add_argument("--until", default=None, help="ISO datetime, event time <  (default: no limit)")
    parser.add_argument("--workers", type=int, default=1, help="reports sent to vLLM at once (default 1)")
    parser.add_argument("--dry-run", action="store_true", help="count only, change nothing")
    args = parser.parse_args(argv)

    model = config.EXTRACTION_MODEL
    db = SessionLocal()
    try:
        references = select_references(db, args.since, args.until, model)
    finally:
        db.close()
    log(f"[backfill] {len(references)} report(s) from {args.since} to {args.until or 'now'} not yet extracted by {model}")
    if args.dry_run or not references:
        return 0

    categories = load_categories()
    category_map = load_category_map()

    def process_one(reference: str) -> bool | None:
        session = SessionLocal()
        try:
            raw = session.query(models.RawEvent).filter_by(reference=reference).first()
            if raw is None:
                return None
            return classify_row(session, raw, categories, category_map)
        finally:
            session.close()

    result = run(references, process_one, workers=args.workers, log=log)
    log(f"[backfill] done: {result}")
    if result["classified"]:
        db = SessionLocal()
        try:
            log(f"[backfill] regrouping: {group_all(db)}")
        finally:
            db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
