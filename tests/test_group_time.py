"""An event is dated by its group's first report, not by the latest one the
dashboard counts: a November accident with a December follow-up stays in
November. Pure: runs without a database. Made-up data only."""

from app.serialize import with_group_time

TS = "الطوابع_الزمنية"


def _row(time):
    return {"event_time": time, "details": {TS: {"وقت_الحدث": time}, "تفاصيل_الحادث": {}}}


def test_event_takes_the_first_report_time():
    row = with_group_time(_row("2026-12-06T10:00:00"),
                          [{"event_time": "2026-11-19T23:53:00"}, {"event_time": "2026-11-20T19:22:00"}])
    assert row["event_time"] == "2026-11-19T23:53:00"
    assert row["details"][TS]["وقت_الحدث"] == "2026-11-19T23:53:00"
    assert row["last_report_time"] == "2026-12-06T10:00:00"


def test_single_report_or_main_already_first_is_unchanged():
    assert with_group_time(_row("2026-11-19T23:53:00"), []) == {**_row("2026-11-19T23:53:00"),
                                                               "last_report_time": "2026-11-19T23:53:00"}
    row = with_group_time(_row("2026-11-19T23:53:00"), [{"event_time": "2026-11-20T10:00:00"}])
    assert row["event_time"] == "2026-11-19T23:53:00"


def test_missing_times_are_ignored_and_details_without_timestamps_get_one():
    row = with_group_time({"event_time": "2026-12-01T00:00:00", "details": {}},
                          [{"event_time": None}, {"event_time": ""}, {"event_time": "2026-11-30T22:00:00"}])
    assert row["event_time"] == "2026-11-30T22:00:00"
    assert row["details"][TS]["وقت_الحدث"] == "2026-11-30T22:00:00"
    assert with_group_time({"event_time": None, "details": {}}, [{"event_time": None}])["event_time"] is None


def test_input_row_is_not_changed():
    row = _row("2026-12-06T10:00:00")
    with_group_time(row, [{"event_time": "2026-11-19T23:53:00"}])
    assert row == _row("2026-12-06T10:00:00")
