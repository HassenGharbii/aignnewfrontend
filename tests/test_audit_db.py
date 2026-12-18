"""Source audit, database side: what the audit reads from our tables, and proof
that it writes nothing. Needs TEST_DATABASE_URL (throwaway Postgres). Made-up data."""

from sqlalchemy import func

from app import config, crud, models
from app.audit import run_audit
from app.audit_db import load_main_rows, load_ours
from app.serialize import event_summary_hash

TRAFFIC = config.CATEGORY
START, END = "2026-11-20T00:00:00", "2026-11-21T00:00:00"


def _store(db, ref, time, actor="SOC_Manager", status="done", is_main=True, group_ref=None,
           category=TRAFFIC, facts=None, text=None):
    text = text or f"نص {ref}"
    crud.upsert_raw_event(db, {"reference": ref, "event_summary": text, "time": time, "actor": actor})
    if status:
        db.add(models.ProcessedEvent(
            reference=ref, status=status, is_main=is_main, group_ref=group_ref or ref,
            source_hash=event_summary_hash(text),
            data={"التصنيف": {"الصنف_الرئيسي": category}, "تفاصيل_الحادث": facts or {}},
        ))
    db.commit()


def test_load_ours_reads_listed_and_approved_in_period(db_session):
    _store(db_session, "IN", "2026-11-20T10:00:00", group_ref="G1")
    _store(db_session, "OP", "2026-11-20T11:00:00", actor="SOC1_OP1", status=None)
    _store(db_session, "EXTRA", "2026-11-20T12:00:00")
    _store(db_session, "OUT", "2026-11-22T10:00:00")
    ours = load_ours(db_session, ["IN", "OP"], START, END)
    assert sorted(ours) == ["EXTRA", "IN", "OP"]
    assert ours["IN"] == {
        "reference": "IN", "approved": True, "event_time": "2026-11-20T10:00:00",
        "summary_hash": event_summary_hash("نص IN"), "status": "done",
        "source_hash": event_summary_hash("نص IN"), "category": TRAFFIC,
        "is_main": True, "group_ref": "G1",
    }
    assert (ours["OP"]["approved"], ours["OP"]["status"], ours["OP"]["category"]) == (False, None, None)


def test_load_main_rows_matches_dashboard_filter(db_session):
    _store(db_session, "MAIN", "2026-11-20T10:00:00", facts={"عدد_الوفيات": 1})
    _store(db_session, "COPY", "2026-11-20T10:30:00", is_main=False, group_ref="MAIN")
    _store(db_session, "OTHER", "2026-11-20T11:00:00", category="أحداث أخرى")
    _store(db_session, "FAILED", "2026-11-20T12:00:00", status="failed")
    _store(db_session, "LATER", "2026-11-22T10:00:00")
    rows = load_main_rows(db_session, START, END)
    assert [r["event_time"] for r in rows] == ["2026-11-20T10:00:00"]
    assert rows[0]["data"]["تفاصيل_الحادث"] == {"عدد_الوفيات": 1}
    assert rows[0]["region"]


def test_audit_writes_nothing_to_db(db_session, tmp_path):
    _store(db_session, "A", "2026-11-20T10:00:00", text="نص مكرر")
    _store(db_session, "B", "2026-11-20T11:00:00", text="نص مكرر")

    def snapshot():
        db_session.expire_all()
        return (
            db_session.query(func.count(models.RawEvent.id)).scalar(),
            sorted((p.reference, p.group_ref, p.is_main, p.status, p.updated_at)
                   for p in db_session.query(models.ProcessedEvent)),
            sorted((r.reference, r.approved, r.summary_hash) for r in db_session.query(models.RawEvent)),
        )

    before = snapshot()
    rows = [{"reference": r, "event_summary": "نص مكرر", "time": t, "actor": "SOC_Manager"}
            for r, t in [("A", "2026-11-20T10:00:00"), ("B", "2026-11-20T11:00:00"), ("NEW", "2026-11-20T12:00:00")]]
    summary = run_audit(
        START, END, tmp_path,
        fetch=lambda s, e: rows,
        ours_for=lambda refs: load_ours(db_session, refs, START, END),
        main_rows=lambda: load_main_rows(db_session, START, END),
    )
    assert summary["distinct_accidents"] == 1 and summary["totals"]["events"] == 2
    assert [g["reference"] for g in summary["gaps"]["missing_here"]] == ["NEW"]
    assert snapshot() == before
