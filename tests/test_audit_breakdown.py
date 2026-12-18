"""Per sub-category totals of what the dashboard shows, and the group check.
Pure: runs without a database. Made-up data only."""

from app.audit_breakdown import breakdown
from app.audit_groups import group_lines

INJURY = "حوادث المرور الناتجة عنها أضرار بدنية جرائم الجولان"
MATERIAL = "حوادث المرور المادية (سيارة خاصة/ إدارية)"


def _row(time, sub, dead=0, injured=0, vehicles=0):
    return {"event_time": time, "sub_category": sub,
            "details": {"تفاصيل_الحادث": {"عدد_الوفيات": dead, "عدد_الإصابات": injured,
                                           "عدد_المركبات": vehicles}}}


def test_breakdown_counts_per_sub_category_in_period():
    rows = [
        _row("2026-11-02T10:00:00", INJURY, dead=1, injured=2, vehicles=2),
        _row("2026-11-30T23:00:00", INJURY, injured=1, vehicles=1),
        _row("2026-11-05T10:00:00", MATERIAL, vehicles=2),
        _row("2026-10-31T23:59:00", INJURY, dead=3),  # before the period
        _row("2026-12-01T00:00:00", INJURY, dead=3),  # end is excluded
    ]
    result = breakdown(rows, "2026-11-01T00:00:00", "2026-12-01T00:00:00")
    assert result == [
        (INJURY, {"events": 2, "with_casualty": 2, "dead": 1, "injured": 3, "vehicles": 3}),
        (MATERIAL, {"events": 1, "with_casualty": 0, "dead": 0, "injured": 0, "vehicles": 2}),
    ]


def test_breakdown_tolerates_missing_fields():
    rows = [{"event_time": "2026-11-02T10:00:00", "sub_category": None, "details": {}},
            {"event_time": None, "sub_category": INJURY, "details": {}}]
    assert breakdown(rows, "2026-11-01T00:00:00", None) == [
        ("غير مصنف", {"events": 1, "with_casualty": 0, "dead": 0, "injured": 0, "vehicles": 0})]


def test_group_lines_in_asked_order_with_missing_ones():
    found = {"B-2": ("A-1", False), "A-1": ("A-1", True)}
    assert group_lines(["A-1", "B-2", "C-3"], found) == [
        "A-1  group=A-1  main=True",
        "B-2  group=A-1  main=False",
        "C-3  not found",
    ]
