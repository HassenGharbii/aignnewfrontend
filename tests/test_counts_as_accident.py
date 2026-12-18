"""A bodily-injury or hit-and-run report with no dead and no injured is not
counted as an accident (checkpoint escapes, dangerous-goods inspections...).
Pure: runs without a database. Made-up data only."""

from app.serialize import counts_as_accident

INJURY = "حوادث المرور الناتجة عنها أضرار بدنية جرائم الجولان"
HIT_RUN = "حادث مرور والفرار"
MATERIAL = "حوادث المرور المادية (سيارة خاصة/ إدارية)"


def _row(sub, dead, injured):
    return {"sub_category": sub, "details": {"تفاصيل_الحادث": {"عدد_الوفيات": dead, "عدد_الإصابات": injured}}}


def test_casualty_sub_categories_without_casualties_are_not_counted():
    assert not counts_as_accident(_row(INJURY, 0, 0))
    assert not counts_as_accident(_row(HIT_RUN + " ", None, 0))
    assert not counts_as_accident(_row(HIT_RUN, None, None))


def test_any_dead_or_injured_counts():
    assert counts_as_accident(_row(INJURY, 1, 0))
    assert counts_as_accident(_row(HIT_RUN, 0, 2))


def test_other_sub_categories_always_count():
    assert counts_as_accident(_row(MATERIAL, 0, 0))
    assert counts_as_accident(_row(None, 0, 0))


def test_missing_extraction_is_kept():
    assert counts_as_accident({"sub_category": INJURY, "details": {}})
    assert counts_as_accident({"sub_category": INJURY, "details": None})
