"""Same-accident rules: same CIN + a shared accident date, and 4-digit citations of
the same unit's earlier report. Pure: runs without a database. Made-up texts shaped
like the November 2026 cases."""

from datetime import date

from app.same_accident import accident_dates, cited_counters, is_events_sub, labelled_cins, new_links

TRAFFIC = "أحداث مرورية"
INJURY = "حوادث المرور الناتجة عنها أضرار بدنية جرائم الجولان"
EVENTS = "أحداث تؤثر على سلامة حركة المرور والجولان ( أشغال، فيضان، مواد لزجة أو صلبة )"
CIN = "صاحب ب ت و رقم 13658956"


def _rep(ref, time, text, category=TRAFFIC, sub=INJURY):
    return {"reference": ref, "event_time": time, "text": text, "category": category, "sub_category": sub}


def _links(reports):
    return [(l["a"], l["b"], l["rule"]) for l in new_links(reports)]


# --- pieces --------------------------------------------------------------------


def test_is_events_sub():
    assert is_events_sub(EVENTS)
    assert not is_events_sub(INJURY)
    assert not is_events_sub(None)


def test_accident_dates_all_formats_within_window():
    text = "يوم 08/11/2026 و 2026/11/09 و 7-11-2026 و 19/11/ 2026"
    assert accident_dates(text, "2026-11-10T01:00:00") == {date(2026, 11, 8), date(2026, 11, 9), date(2026, 11, 7)}


def test_accident_dates_ignore_birth_and_id_dates():
    text = "مولود في 01/05/2004 صاحب ب ت و رقم 11474051 بتاريخ 20/10/2023 ، الحادث يوم 2026/11/02"
    assert accident_dates(text, "2026-11-02T22:00:00") == {date(2026, 11, 2)}


def test_accident_dates_without_time_or_text():
    assert accident_dates("يوم 08/11/2026", None) == set()
    assert accident_dates(None, "2026-11-10T01:00:00") == set()


def test_labelled_cins():
    assert labelled_cins("الهاتف 22123456 " + CIN + " بطاقة التعريف الوطنية عدد 03175990") == {"13658956", "03175990"}


def test_cited_counters():
    assert cited_counters("تبعا لاعلامنا السريع 6234بتاريخ 09/11/2026") == {"6234"}
    assert cited_counters("تبعا للاشعار الفوري عدد 2378 بتاريخ 16/11/2026") == {"2378"}
    assert cited_counters("تبعـــا لبطاقة الاشعار الفوري عدد 4109 المتعلقة") == {"4109"}
    assert cited_counters("تبعا لبطاقة الاشعار الفوري عدد 108366 بتاريخ") == set()  # 6 digits: existing rule
    assert cited_counters("اصطدام عدد 2026 سيارات ، رقم 8066 تونس 184") == set()
    assert cited_counters(None) == set()


def test_year_like_numbers_are_citations_only_after_adad():
    assert cited_counters("إعلامكم أن المسمى مولود سنة 1957") == set()
    assert cited_counters("تبعا لإعلامنا السريع 2026 بخصوص") == set()
    assert cited_counters("تبعا للاشعار الفوري عدد 2026 بتاريخ") == {"2026"}
    assert cited_counters("تبعا لإعلامنا السريع 1856 بخصوص") == {"1856"}


# --- CIN + date ------------------------------------------------------------------


def test_same_cin_and_shared_date_links():
    reports = [
        _rep("150000-6234-117503", "2026-11-09T22:05:00", f"في يوم 08/11/2026 حادث {CIN}"),
        _rep("150000-9999-117841", "2026-11-10T01:09:00", f"اليوم 09/11/2026 بخصوص حادث يوم 08/11/2026 {CIN}"),
    ]
    assert new_links(reports) == [
        {"a": "150000-6234-117503", "b": "150000-9999-117841", "rule": "cin", "detail": "13658956 2026-11-08"}
    ]


def test_same_person_two_accidents_on_different_dates_stay_separate():
    reports = [
        _rep("A-0001-000001", "2026-11-10T20:00:00", f"اليوم 10/11/2026 حادث أول {CIN}"),
        _rep("A-0002-000002", "2026-11-12T20:00:00", f"اليوم 12/11/2026 حادث ثان {CIN}"),
    ]
    assert new_links(reports) == []


def test_follow_up_two_weeks_later_with_same_cin_and_accident_date_links():
    # An injured person dies two weeks after the accident: the follow-up joins it.
    reports = [
        _rep("A-0001-000001", "2026-11-01T20:00:00", f"حادث يوم 01/11/2026 جريحان {CIN}"),
        _rep("A-0002-000002", "2026-11-15T21:00:00", f"وفاة أحد جرحى حادث يوم 01/11/2026 {CIN}"),
    ]
    assert _links(reports) == [("A-0001-000001", "A-0002-000002", "cin")]


def test_same_cin_more_than_30_days_apart_stays_separate():
    reports = [
        _rep("A-0001-000001", "2026-10-01T20:00:00", f"حادث يوم 01/10/2026 {CIN}"),
        _rep("A-0002-000002", "2026-11-01T21:00:00", f"تذكير بحادث يوم 01/10/2026 حادث يوم 01/11/2026 {CIN}"),
    ]
    assert new_links(reports) == []


def test_cin_seen_on_three_accident_dates_is_ignored():
    # An officer's or a tow-truck driver's CIN, not a victim's: two reports of
    # different accidents on the same day must not be joined through it.
    reports = []
    for n, day in enumerate((3, 9, 16), start=1):
        reports.append(_rep(f"A-{n}1-0000{n}1", f"2026-11-{day:02d}T10:00:00", f"حادث يوم {day:02d}/11/2026 {CIN}"))
        reports.append(_rep(f"A-{n}2-0000{n}2", f"2026-11-{day:02d}T18:00:00", f"حادث آخر يوم {day:02d}/11/2026 {CIN}"))
    assert new_links(reports) == []


def test_cin_on_two_accident_dates_still_links():
    reports = [
        _rep("A-0001-000001", "2026-11-03T10:00:00", f"حادث يوم 03/11/2026 {CIN}"),
        _rep("A-0002-000002", "2026-11-04T10:00:00", f"متابعة حادث يوم 03/11/2026 {CIN}"),
        _rep("A-0003-000003", "2026-11-20T10:00:00", f"حادث يوم 20/11/2026 {CIN}"),
        _rep("A-0004-000004", "2026-11-21T10:00:00", f"متابعة حادث يوم 20/11/2026 {CIN}"),
    ]
    assert _links(reports) == [("A-0001-000001", "A-0002-000002", "cin"),
                               ("A-0003-000003", "A-0004-000004", "cin")]


def test_cin_rule_needs_same_category_and_skips_events():
    text = f"حادث يوم 11/11/2026 {CIN}"
    other = [_rep("A-0001-000001", "2026-11-11T13:00:00", text),
             _rep("B-0001-000002", "2026-11-12T01:00:00", text + " .", category="جرائم")]
    assert new_links(other) == []
    events = [_rep("A-0001-000001", "2026-11-11T13:00:00", text),
              _rep("B-0001-000002", "2026-11-12T01:00:00", text + " غلق الطريق", sub=EVENTS)]
    assert new_links(events) == []


def test_cin_rule_without_time_does_not_crash():
    text = f"حادث يوم 11/11/2026 {CIN}"
    assert new_links([_rep("A-0001-000001", None, text), _rep("A-0002-000002", "", text)]) == []


# --- 4-digit citations -----------------------------------------------------------------


def test_citation_links_same_unit_and_counter():
    reports = [
        _rep("160000-4109-125107", "2026-11-19T23:53:00", "حادث مرور اصطدام ثلاث سيارات"),
        _rep("160000-4125-125559", "2026-11-20T19:22:00", "تبعا لبطاقة الاشعار الفوري عدد 4109 المتعلقة بوفاة"),
    ]
    assert new_links(reports) == [
        {"a": "160000-4109-125107", "b": "160000-4125-125559", "rule": "citation", "detail": "4109"}
    ]


def test_citation_of_another_unit_is_not_linked():
    reports = [
        _rep("150000-4109-125107", "2026-11-19T23:53:00", "حادث مرور"),
        _rep("160000-4125-125559", "2026-11-20T19:22:00", "تبعا لبطاقة الاشعار الفوري عدد 4109"),
    ]
    assert new_links(reports) == []


def test_citation_must_point_back_at_most_60_days():
    later = [_rep("160000-4109-125107", "2026-11-21T10:00:00", "حادث مرور"),
             _rep("160000-4125-125559", "2026-11-20T19:22:00", "تبعا للاشعار عدد 4109")]
    assert new_links(later) == []
    old = [_rep("160000-4109-100000", "2026-08-01T10:00:00", "حادث مرور"),
           _rep("160000-4125-125559", "2026-11-20T19:22:00", "تبعا للاشعار عدد 4109")]
    assert new_links(old) == []


def test_citation_skips_events_reports():
    reports = [
        _rep("190000-7627-131378", "2026-11-29T12:04:00", "متابعة حادث", sub=EVENTS),
        _rep("190000-7644-131600", "2026-11-29T20:32:00", "تبعا لإعلامنا السريع عدد 7627 غلق الطريق", sub=EVENTS),
    ]
    assert new_links(reports) == []


# --- plates, person (name + birth date), road + km ---------------------------

from app.same_accident import person_keys, road_points, vehicle_plates  # noqa: E402


def test_vehicle_plates_all_forms():
    text = "رقم 8066 تونس 184 و رقم 270291 ن ت و ن.ت 278921 وجرار ليبي رقم 16843 - 25 و رقم 09-160832"
    assert vehicle_plates(text) == {"8066 تونس 184", "270291 ن ت", "278921 ن ت", "16843-25", "160832-09"}
    assert vehicle_plates("مولود في 10-08-1983 و 2026/11/01") == set()
    assert vehicle_plates(None) == set()


def test_person_keys_name_and_birth_date():
    a = 'يقودها المدعو"" منتصر بن حامد بنعلية"" مولود في 15/11/1995 عامل يومي'
    b = 'يقودها المدعو"" منتصر بن حامد بنعلية"" تونسي مولود في 15/11/1995 عامل'
    assert person_keys(a) == person_keys(b) == {"حامد بنعلية 1995-11-15"}
    assert person_keys("مولود في 2026/13/40") == set()
    assert person_keys(None) == set()


def test_road_points():
    assert road_points("بالطريق المحلية 760 كلم 37 مستوى منطقة القويرة") == {"محلية 760 37"}
    assert road_points("بالطريق المحلية رقم 760 كلم 37 + 200 متر") == {"محلية 760 37"}
    assert road_points("الطريق الوطنية رقم 01 كم 274+200 متر") == {"وطنية 1 274"}
    assert road_points("الطريق الجهوية رقم 27 مستوى منطقة المريقب") == set()


def test_same_person_and_shared_date_links():
    a = 'اليوم 03/11/2026 الساعة 17:45 يقودها المدعو"" منتصر بن حامد بنعلية"" مولود في 15/11/1995'
    b = 'اليوم 03/11/2026 الساعة 17:45 يقودها المدعو"" منتصر بن حامد بنعلية"" تونسي مولود في 15/11/1995'
    assert _links([_rep("060000-4390-113441", "2026-11-04T00:27:00", a),
                   _rep("060000-4408-113752", "2026-11-04T12:18:00", b)]) == [
        ("060000-4390-113441", "060000-4408-113752", "person")]


def test_same_plate_and_shared_date_links():
    a = "اليوم 2026/11/21 الساعة 12.00 جرار طرقي رقم 16843 - 25"
    b = "اليوم الخميس 21/11/2026 الساعة 12.00 جرار طرقي رقم 16843 - 25"
    assert _links([_rep("090000-2343-126124", "2026-11-21T15:45:00", a),
                   _rep("090000-2357-126524", "2026-11-22T08:17:00", b)]) == [
        ("090000-2343-126124", "090000-2357-126524", "plate")]


def test_same_plate_on_other_dates_stays_separate():
    assert _links([_rep("A-0001-000001", "2026-11-02T10:00:00", "اليوم 02/11/2026 رقم 8066 تونس 184"),
                   _rep("A-0002-000002", "2026-11-09T10:00:00", "اليوم 09/11/2026 رقم 8066 تونس 184")]) == []


def test_same_road_km_and_date_within_two_days_links():
    a = "اليوم 07/11/2026 الساعة 11:30 بالطريق المحلية 760 كلم 37 مستوى منطقة القويرة"
    b = "وقوع حادث مرور بالطريق المحلية رقم 760 كلم 37 مستوى منطقة القويرة . اليوم 2026/11/07 وفاة المترجل"
    assert _links([_rep("190000-6549-116164", "2026-11-07T16:08:00", a),
                   _rep("190000-6559-116271", "2026-11-07T18:40:00", b)]) == [
        ("190000-6549-116164", "190000-6559-116271", "road")]


def test_same_road_km_more_than_two_days_apart_stays_separate():
    a = "اليوم 07/11/2026 بالطريق المحلية 760 كلم 37"
    b = "تبعا للحادث يوم 07/11/2026 بالطريق المحلية 760 كلم 37 وفاة"
    assert _links([_rep("A-0001-000001", "2026-11-07T16:00:00", a),
                   _rep("A-0002-000002", "2026-11-12T16:00:00", b)]) == []


def test_plate_person_road_rules_apply_to_traffic_only():
    other = "أحداث أمنية"
    a = "اليوم 12/10/2026 حل سياح على متن وسيلة رقم 341 تونس 252 بالطريق الوطنية رقم 5 كلم 10 المدعو علي بن صالح الجبالي مولود في 01/01/1980"
    b = "اليوم 12/10/2026 غادر السياح على متن وسيلة رقم 341 تونس 252 بالطريق الوطنية رقم 5 كلم 10 المدعو علي بن صالح الجبالي مولود في 01/01/1980"
    assert _links([_rep("130000-2323-099478", "2026-10-12T16:29:00", a, category=other),
                   _rep("230000-1752-101076", "2026-10-13T10:00:00", b, category=other)]) == []
    assert {rule for _a, _b, rule in _links([_rep("130000-2323-099478", "2026-10-12T16:29:00", a),
                                              _rep("230000-1752-101076", "2026-10-13T10:00:00", b)])} == {
        "plate", "person", "road"}
