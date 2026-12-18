"""audit's counted rows come from the dashboard rows: same exclusions, same
dates. Pure: no database. Made-up data only."""

from app.audit_db import main_rows_from_dashboard

INJURY = "حوادث المرور الناتجة عنها أضرار بدنية جرائم الجولان"


def _row(time, dead, injured, region="تونس"):
    return {"event_time": time, "region": region, "sub_category": INJURY,
            "details": {"تفاصيل_الحادث": {"عدد_الوفيات": dead, "عدد_الإصابات": injured}}}


def test_keeps_period_and_skips_reports_that_are_not_accidents():
    rows = [_row("2026-11-03T10:00:00", 0, 2), _row("2026-11-02T10:00:00", 1, 0),
            _row("2026-11-04T10:00:00", 0, 0), _row("2026-12-01T00:00:00", 0, 3)]
    got = main_rows_from_dashboard(rows, "2026-11-01T00:00:00", "2026-12-01T00:00:00")
    assert [r["event_time"] for r in got] == ["2026-11-02T10:00:00", "2026-11-03T10:00:00"]
    assert got[0] == {"event_time": "2026-11-02T10:00:00", "region": "تونس", "data": rows[1]["details"]}
