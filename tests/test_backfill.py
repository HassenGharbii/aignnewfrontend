"""python -m app.backfill: re-extract a time range with the current model."""

import threading
import time

from app import crud, models
from app.backfill import run, select_references

NEW_MODEL = "Qwen/Qwen3-14B-AWQ"
OLD_MODEL = "Qwen/Qwen3-8B-AWQ"


def _report(db, ref, time_, model=OLD_MODEL, processed=True, approved=True, **fields):
    crud.upsert_raw_event(
        db, {"reference": ref, "event_summary": f"نص {ref}", "time": time_, "actor": "SOC_Manager"}
    )
    raw = db.query(models.RawEvent).filter_by(reference=ref).one()
    raw.approved = approved
    if processed:
        db.add(models.ProcessedEvent(reference=ref, data={}, status="done", extraction_model=model, **fields))
    db.commit()


def test_selects_range_oldest_first_and_skips_done_edited_and_unapproved(db_session):
    _report(db_session, "before", "2026-10-31T23:59:59")
    _report(db_session, "late", "2026-11-20T08:00:00")
    _report(db_session, "early", "2026-11-01T00:00:00")
    _report(db_session, "never_processed", "2026-11-05T00:00:00", processed=False)
    _report(db_session, "already_new", "2026-11-06T00:00:00", model=NEW_MODEL)
    _report(db_session, "edited", "2026-11-07T00:00:00", is_edited=True)
    _report(db_session, "not_approved", "2026-11-08T00:00:00", approved=False)
    _report(db_session, "no_model", "2026-11-09T00:00:00", model=None)

    refs = select_references(db_session, "2026-11-01T00:00:00", None, NEW_MODEL)

    assert refs == ["early", "never_processed", "no_model", "late"]


def test_until_is_exclusive(db_session):
    _report(db_session, "in", "2026-11-30T23:59:59")
    _report(db_session, "out", "2026-12-01T00:00:00")
    assert select_references(db_session, "2026-11-01T00:00:00", "2026-12-01T00:00:00", NEW_MODEL) == ["in"]


def test_run_counts_outcomes_and_survives_errors():
    outcomes = {"a": True, "b": False, "c": None, "d": True}

    def process(ref):
        if ref == "boom":
            raise RuntimeError("vLLM down")
        return outcomes[ref]

    lines = []
    result = run(["a", "b", "c", "boom", "d"], process, workers=2, log=lines.append, every=2)

    assert result == {"total": 5, "classified": 2, "failed": 2, "skipped": 1}
    assert any("boom" in line and "vLLM down" in line for line in lines)
    assert lines[-1].startswith("[backfill] 5/5 ")


def test_run_sends_reports_in_parallel():
    active = peak = 0
    lock = threading.Lock()

    def process(ref):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return True

    run([str(i) for i in range(8)], process, workers=4, log=lambda _: None)

    assert peak == 4
