"""One row per counted bodily-injury or hit-and-run accident, with the clues
duplicates share (CIN, plate, same place within hours). Pure: no database.
Made-up data only."""

from app.audit_casualties import casualty_rows, plates

INJURY = "حوادث المرور الناتجة عنها أضرار بدنية جرائم الجولان"
HIT_RUN = "حادث مرور والفرار"
MATERIAL = "حوادث المرور المادية (سيارة خاصة/ إدارية)"


def _ev(ref, time, text, sub=INJURY, region="صفاقس", injured=1, area="ساقية الزيت"):
    return {"reference": ref, "group_ref": ref, "event_time": time, "region": region,
            "sub_category": sub, "event_summary": text, "versions": [],
            "details": {"تفاصيل_الحادث": {"عدد_الوفيات": 0, "عدد_الإصابات": injured, "عدد_المركبات": 2},
                        "الموقع": {"المعتمدية": area}}}


def test_plates():
    assert plates("سيارة رقم 8066 تونس 184 وشاحنة 123 تونس 45") == {"8066 تونس 184", "123 تونس 45"}
    assert plates(None) == set()


def test_only_injury_and_hit_and_run_in_period():
    rows = casualty_rows([
        _ev("A-1", "2026-11-02T10:00:00", "حادث"),
        _ev("A-2", "2026-11-03T10:00:00", "حادث", sub=HIT_RUN),
        _ev("A-3", "2026-11-04T10:00:00", "حادث", sub=MATERIAL),
        _ev("A-4", "2026-12-01T00:00:00", "حادث"),
    ], "2026-11-01T00:00:00", "2026-12-01T00:00:00")
    assert [r["reference"] for r in rows] == ["A-1", "A-2"]


def test_clues_shared_with_another_accident():
    text = "صاحب ب ت و رقم 13658956 سيارة رقم 8066 تونس 184"
    rows = casualty_rows([
        _ev("A-1", "2026-11-02T10:00:00", text),
        _ev("B-1", "2026-11-02T12:30:00", "حادث آخر " + text, region="صفاقس"),
        _ev("C-1", "2026-11-02T11:00:00", "حادث بعيد", region="تونس", area="باردو"),
    ], "2026-11-01T00:00:00", None)
    by_ref = {r["reference"]: r for r in rows}
    assert by_ref["A-1"]["same_cin_as"] == "B-1"
    assert by_ref["A-1"]["same_plate_as"] == "B-1"
    assert by_ref["A-1"]["same_place_3h_as"] == "B-1"
    assert by_ref["C-1"]["same_cin_as"] == by_ref["C-1"]["same_plate_as"] == by_ref["C-1"]["same_place_3h_as"] == ""
    assert by_ref["A-1"]["cins"] == "13658956" and by_ref["A-1"]["plates"] == "8066 تونس 184"
    assert by_ref["A-1"]["injured"] == 1 and by_ref["A-1"]["vehicles"] == 2 and by_ref["A-1"]["area"] == "ساقية الزيت"
