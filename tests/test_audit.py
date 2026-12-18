"""Source audit, the command: totals, margin handling, report files, failures.
The database is replaced by plain loaders: runs without a database. Made-up data."""

from app import config
from app.audit import dashboard_totals, distinct_accidents, run_audit
from app.serialize import event_summary_hash

TRAFFIC = config.CATEGORY
START, END = "2026-11-20T00:00:00", "2026-11-21T00:00:00"

ALL_FILES = {
    "funnel_by_day.csv", "repeated_references.csv", "missing_here.csv", "not_approved_here.csv",
    "approved_here_not_at_source.csv", "text_differs.csv", "not_reextracted.csv",
    "failed_or_unprocessed.csv", "duplicates_missed.csv", "duplicates_agreed.csv",
    "merged_without_signal.csv", "totals_by_day.csv", "totals_by_region.csv",
}


def _src(ref, text, time):
    return {"reference": ref, "event_summary": text, "time": time, "actor": "SOC_Manager"}


def _ours(ref, text, time, group_ref=None, is_main=True):
    return {
        "reference": ref, "approved": True, "event_time": time,
        "summary_hash": event_summary_hash(text), "status": "done",
        "source_hash": event_summary_hash(text), "category": TRAFFIC,
        "is_main": is_main, "group_ref": group_ref or ref,
    }


def _main_row(time, region, facts):
    return {"event_time": time, "region": region, "data": None if facts is None else {"تفاصيل_الحادث": facts}}


def test_totals_treat_missing_counts_as_zero():
    rows = [
        _main_row("2026-11-20T10:00:00", "تونس", {"عدد_الوفيات": 2, "عدد_الإصابات": None}),
        _main_row("2026-11-20T11:00:00", "تونس", None),
        _main_row("2026-11-21T09:00:00", "صفاقس", {"عدد_الإصابات": 3}),
    ]
    t = dashboard_totals(rows)
    assert (t["events"], t["dead"], t["injured"]) == (3, 2, 3)
    assert t["by_day"]["2026-11-20"] == {"events": 2, "dead": 2, "injured": 0}
    assert t["by_region"] == {"تونس": 2, "صفاقس": 1}


def test_distinct_accidents_merges_chains():
    assert distinct_accidents(["A", "B", "C", "D"], [{"a": "A", "b": "B"}, {"a": "B", "b": "C"}]) == 2


def test_distinct_accidents_links_through_outside_reference():
    # A and B are both copies of M (in the margin): one accident.
    assert distinct_accidents(["A", "B"], [{"a": "A", "b": "M"}, {"a": "B", "b": "M"}]) == 1


def _fake_fetch(rows):
    calls = []

    def fetch(start, end):
        calls.append((start, end))
        return rows

    fetch.calls = calls
    return fetch


def _run(tmp_path, rows, ours, main_rows=()):
    fetch = _fake_fetch(rows)
    summary = run_audit(
        START, END, tmp_path,
        fetch=fetch,
        ours_for=lambda refs: {r: v for r, v in ours.items()},
        main_rows=lambda: list(main_rows),
    )
    return summary, fetch


def test_margin_reports_pair_but_do_not_count(tmp_path):
    text = "حادث مرور بالطريق الوطنية"
    rows = [_src("M", text, "2026-11-19T23:00:00"), _src("A", text, "2026-11-20T01:00:00")]
    ours = {"M": _ours("M", text, "2026-11-19T23:00:00"), "A": _ours("A", text, "2026-11-20T01:00:00")}
    summary, fetch = _run(tmp_path, rows, ours)
    assert fetch.calls == [("2026-11-18T00:00:00", END)]
    assert list(summary["funnel"]) == ["2026-11-20"]
    assert summary["funnel"]["2026-11-20"]["source_rows"] == 1
    assert summary["gaps"]["approved_here_not_at_source"] == []
    assert [(p["a"], p["b"]) for p in summary["duplicates"]["missed"]] == [("A", "M")]
    assert "M" in (tmp_path / "duplicates_missed.csv").read_text(encoding="utf-8-sig")


def test_pairs_entirely_in_margin_are_dropped(tmp_path):
    text = "نص مكرر"
    rows = [_src("M1", text, "2026-11-19T10:00:00"), _src("M2", text, "2026-11-19T11:00:00")]
    summary, _ = _run(tmp_path, rows, {})
    assert summary["duplicates"]["missed"] == []


def test_writes_one_csv_per_check(tmp_path):
    rows = [_src("A", "نص", "2026-11-20T10:00:00")]
    _run(tmp_path, rows, {"A": _ours("A", "نص", "2026-11-20T10:00:00")},
         [_main_row("2026-11-20T10:00:00", "تونس", {"عدد_الوفيات": 1})])
    assert {p.name for p in tmp_path.iterdir()} == ALL_FILES
    funnel_csv = (tmp_path / "funnel_by_day.csv").read_text(encoding="utf-8-sig").splitlines()
    assert funnel_csv[0].startswith("day,source_rows,source_refs")
    assert funnel_csv[1].startswith("2026-11-20,1,1,1,1,1,")


def test_summary_compares_dashboard_with_distinct_accidents(tmp_path):
    text = "نص مكرر"
    rows = [_src("A", text, "2026-11-20T10:00:00"), _src("B", text, "2026-11-20T11:00:00")]
    ours = {"A": _ours("A", text, "2026-11-20T10:00:00"), "B": _ours("B", text, "2026-11-20T11:00:00")}
    main_rows = [_main_row("2026-11-20T10:00:00", "تونس", {}), _main_row("2026-11-20T11:00:00", "تونس", {})]
    summary, _ = _run(tmp_path, rows, ours, main_rows)
    assert summary["totals"]["events"] == 2
    assert summary["distinct_accidents"] == 1



def test_source_failure_exits_1_and_writes_nothing(tmp_path, monkeypatch, capsys):
    import requests

    from app import audit

    def boom(start, end):
        raise requests.ConnectionError("source down")

    monkeypatch.setattr(audit, "fetch_approved", boom)
    out = tmp_path / "o"
    assert audit.main(["--start", START, "--end", END, "--out", str(out)]) == 1
    assert not out.exists()
    assert "source down" in capsys.readouterr().out


def test_totals_count_no_death_for_road_event_reports():
    events_sub = "أحداث تؤثر على سلامة حركة المرور والجولان ( أشغال، فيضان، مواد لزجة أو صلبة )"
    row = {"event_time": "2026-11-20T10:00:00", "region": "تونس",
           "data": {"التصنيف": {"الصنف_الفرعي": events_sub}, "تفاصيل_الحادث": {"عدد_الوفيات": 1}}}
    t = dashboard_totals([row])
    assert (t["events"], t["dead"]) == (1, 0)
