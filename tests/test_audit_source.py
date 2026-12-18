"""Source audit, source side: approved rows from the source compared with what we
store and process. Pure functions: runs without a database. Made-up data only."""

from app import config
from app.audit_source import (
    day_of,
    fetch_approved,
    funnel,
    gaps,
    latest_by_reference,
    repeated_references,
)
from app.serialize import event_summary_hash

TRAFFIC = config.CATEGORY
DAY = "2026-11-20"


def _src(ref, text="نص", time=f"{DAY}T10:00:00"):
    return {"reference": ref, "event_summary": text, "time": time, "actor": "SOC_Manager"}


def _ours(ref, text="نص", approved=True, status="done", category=TRAFFIC, is_main=True, source_text=None):
    return {
        "reference": ref,
        "approved": approved,
        "event_time": f"{DAY}T10:00:00",
        "summary_hash": event_summary_hash(text),
        "status": status,
        "source_hash": event_summary_hash(text if source_text is None else source_text) if status else None,
        "category": category if status == "done" else None,
        "is_main": is_main if status else None,
    }


def test_day_of():
    assert day_of("2026-11-20T23:59:00") == "2026-11-20"
    assert day_of(None) == "unknown"
    assert day_of("") == "unknown"


def test_latest_by_reference_keeps_newest_text():
    rows = [_src("R1", "new", f"{DAY}T09:00:00"), _src("R1", "old", f"{DAY}T08:00:00")]
    assert latest_by_reference(rows)["R1"]["event_summary"] == "new"


def test_repeated_references_counts_texts():
    rows = [_src("R1", "a"), _src("R1", "b"), _src("R2", "c"), _src("R3", "d"), _src("R3", "d")]
    assert repeated_references(rows) == [
        {"reference": "R1", "count": 2, "distinct_texts": 2},
        {"reference": "R3", "count": 2, "distinct_texts": 1},
    ]


def test_funnel_per_day():
    rows = [_src("R1"), _src("R1"), _src("R2"), _src("R3"), _src("R4"), _src("R5")]
    ours = {
        "R1": _ours("R1"),                         # counted
        "R2": _ours("R2", status="failed"),
        "R4": _ours("R4", is_main=False),          # traffic, not main
        "R5": _ours("R5", category="أحداث أخرى"),  # done, other category
    }
    f = funnel(rows, ours)[DAY]
    assert f == {
        "source_rows": 6, "source_refs": 5, "stored": 4, "approved_here": 4,
        "done": 3, "failed": 1, "skipped": 0, "not_processed": 0,
        "traffic": 2, "counted": 1,
    }


def test_funnel_counts_not_processed_and_ignores_unapproved():
    rows = [_src("A"), _src("B")]
    ours = {"A": _ours("A", status=None), "B": _ours("B", approved=False, status=None)}
    f = funnel(rows, ours)[DAY]
    assert (f["stored"], f["approved_here"], f["not_processed"]) == (2, 1, 1)


def test_gaps_each_kind():
    rows = [_src(r) for r in ["OK", "MISSING", "OPCOPY", "CHANGED", "STALE", "FAILED", "NOPROC", "SKIP"]]
    rows[3] = _src("CHANGED", "النص المصحح")
    ours = {
        "OK": _ours("OK"),
        "OPCOPY": _ours("OPCOPY", approved=False, status=None),
        "CHANGED": _ours("CHANGED", text="النص القديم"),
        "STALE": _ours("STALE", source_text="نص استخرج سابقا"),
        "FAILED": _ours("FAILED", status="failed"),
        "NOPROC": _ours("NOPROC", status=None),
        "SKIP": _ours("SKIP", status="skipped"),
        "EXTRA": _ours("EXTRA"),
    }
    g = gaps(rows, ours)
    refs = {kind: [i["reference"] for i in items] for kind, items in g.items()}
    assert refs == {
        "missing_here": ["MISSING"],
        "not_approved_here": ["OPCOPY"],
        "approved_here_not_at_source": ["EXTRA"],
        "text_differs": ["CHANGED"],
        "not_reextracted": ["STALE"],
        "failed_or_unprocessed": ["FAILED", "NOPROC", "SKIP"],
    }
    assert all(i["day"] == DAY for items in g.values() for i in items)


def test_fetch_approved_pages_until_short_page(monkeypatch):
    calls = []

    class _Resp:
        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            pass

        def json(self):
            return self.body

    pages = {1: [_src("A"), _src("B")], 2: [_src("C"), _src("D")], 3: [_src("E")]}

    def fake_get(url, params, timeout):
        calls.append((url, dict(params)))
        return _Resp(pages[params["page"]])

    monkeypatch.setattr("app.audit_source.requests.get", fake_get)
    rows = fetch_approved("2026-11-20T00:00:00", "2026-11-21T00:00:00", page_size=2)
    assert [r["reference"] for r in rows] == ["A", "B", "C", "D", "E"]
    assert calls[0][0] == f"{config.API_BASE_URL}/approved_events"
    assert calls[0][1] == {
        "start": "2026-11-20T00:00:00", "end": "2026-11-21T00:00:00",
        "soc_manager": "true", "page": 1, "page_size": 2,
    }
    assert len(calls) == 3


def test_fetch_approved_without_end_omits_it(monkeypatch):
    seen = {}

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return []

    def fake_get(url, params, timeout):
        seen.update(params)
        return _Resp()

    monkeypatch.setattr("app.audit_source.requests.get", fake_get)
    assert fetch_approved("2026-11-20T00:00:00", None) == []
    assert "end" not in seen
