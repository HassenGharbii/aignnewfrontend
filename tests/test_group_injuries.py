"""A follow-up reports a death among the earlier injured: the event shows the
follow-up's deaths and the group's highest injured count minus the new deaths.
Pure: runs without a database. Made-up data only."""

from app.serialize import with_group_injuries


def _row(dead, injured):
    return {"details": {"تفاصيل_الحادث": {"عدد_الوفيات": dead, "عدد_الإصابات": injured}},
            "severity": "x", "priority": 9}


def _shown(row):
    facts = row["details"]["تفاصيل_الحادث"]
    return facts["عدد_الوفيات"], facts["عدد_الإصابات"]


def test_injured_person_dies_later():
    # Accident: 0 dead, 2 injured. Two weeks later: «وفاة أحد المصابين», injuries not restated.
    row = with_group_injuries(_row(1, 0), [{"deaths": 0, "injuries": 2}])
    assert _shown(row) == (1, 1)
    assert row["severity"] == "حرج" and row["priority"] == 1


def test_follow_up_that_restates_everything_is_kept():
    assert _shown(with_group_injuries(_row(1, 1), [{"deaths": 0, "injuries": 2}])) == (1, 1)
    assert _shown(with_group_injuries(_row(1, 2), [{"deaths": 0, "injuries": 2}])) == (1, 2)


def test_later_report_with_no_injuries_keeps_the_earlier_injured():
    row = with_group_injuries(_row(0, 0), [{"deaths": 0, "injuries": 3}])
    assert _shown(row) == (0, 3)
    assert row["severity"] == "مرتفع"


def test_no_versions_or_missing_numbers_change_nothing():
    row = _row(1, 0)
    assert with_group_injuries(row, []) == row
    assert _shown(with_group_injuries(_row(1, 0), [{"deaths": None, "injuries": None}])) == (1, 0)
    assert with_group_injuries({"details": {}, "severity": "x"}, [{"deaths": 0, "injuries": 2}]) == {
        "details": {}, "severity": "x"}


def test_input_row_is_not_changed():
    row = _row(1, 0)
    with_group_injuries(row, [{"deaths": 0, "injuries": 2}])
    assert _shown(row) == (1, 0)
