"""Deaths check: one row per counted traffic report with deaths, with clues about
why it may be wrong. Pure function: runs without a database. Made-up data."""

from types import SimpleNamespace

from app.audit_deaths import death_rows

CIN = "ب.ت.و 01234567"


def _pair(ref, time, dead, text, sub="حادث مرور"):
    processed = SimpleNamespace(
        reference=ref, group_ref=ref,
        data={"تفاصيل_الحادث": {"عدد_الوفيات": dead, "عدد_الإصابات": 1},
              "التصنيف": {"الصنف_الفرعي": sub}},
    )
    raw = SimpleNamespace(reference=ref, event_time=time, event_summary=text)
    return processed, raw


def test_death_rows_keeps_period_and_deaths_and_flags_clues():
    pairs = [
        _pair("A", "2026-11-05T10:00:00", 1, f"حادث مرور توفي السائق {CIN}"),
        _pair("B", "2026-11-05T12:00:00", 1, f"تبعا للإعلام عدد 120001 فارق الحياة {CIN}"),
        _pair("C", "2026-11-06T10:00:00", 2, "اصطدام سيارتين وإصابة شخصين"),
        _pair("D", "2026-11-07T10:00:00", 0, "حادث بدون وفيات"),
        _pair("E", "2026-12-02T10:00:00", 1, "توفي"),
    ]
    rows = death_rows(pairs, "2026-11-01T00:00:00", "2026-12-01T00:00:00", region_of=lambda p, r: "تونس")
    by_ref = {r["reference"]: r for r in rows}
    assert sorted(by_ref) == ["A", "B", "C"]
    assert (by_ref["A"]["death_word_in_text"], by_ref["C"]["death_word_in_text"]) == (True, False)
    assert by_ref["B"]["cites"] == "120001"
    assert by_ref["A"]["cin_in_other_dead_report"] and by_ref["B"]["cin_in_other_dead_report"]
    assert not by_ref["C"]["cin_in_other_dead_report"]
    assert by_ref["C"]["dead"] == 2 and by_ref["A"]["region"] == "تونس"


def test_road_event_reports_are_not_listed():
    events_sub = "أحداث تؤثر على سلامة حركة المرور والجولان ( أشغال، فيضان، مواد لزجة أو صلبة )"
    pairs = [_pair("P", "2026-11-13T20:30:00", 1, "غلق الطريق احتجاجا على حادث مرور قاتل", sub=events_sub)]
    assert death_rows(pairs, "2026-11-01T00:00:00", "2026-12-01T00:00:00", region_of=lambda p, r: "x") == []
