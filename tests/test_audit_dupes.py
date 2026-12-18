"""Source audit, duplicates: found with the audit's own rules, then compared with our
groups. Pure functions: runs without a database. Made-up data only."""

from app.audit_dupes import (
    compare_with_groups,
    duplicate_pairs,
    find_cins,
    find_citations,
    normalize,
)


def _r(text, time="2026-11-20T10:00:00"):
    return {"event_summary": text, "time": time}


def _pairs(reports):
    return [(p["a"], p["b"]) for p in duplicate_pairs(reports)]


def test_normalize_drops_diacritics_tatweel_and_spaces():
    assert normalize("  حادثُ   مـرور\n") == "حادث مرور"
    assert normalize(None) == ""


def test_same_text_after_normalizing():
    reps = {"A": _r("حادثُ  مرور"), "B": _r("حادث مرور", "2026-11-25T10:00:00")}
    assert duplicate_pairs(reps) == [{"a": "A", "b": "B", "signals": ["same_text"]}]


def test_cin_needs_its_label_and_exactly_8_digits():
    text = "الهاتف 22123456 ، ب.ت.و عدد 01234567 ، بطاقة التعريف الوطنية رقم: 07654321 و ب ت و 123456789"
    assert find_cins(text) == {"01234567", "07654321"}


def test_same_cin_only_within_48h():
    cin = "صدم المدعو فلان ب.ت.و 01234567"
    reps = {
        "A": _r(cin + " نص أ", "2026-11-20T10:00:00"),
        "B": _r(cin + " نص ب", "2026-11-22T09:00:00"),
        "C": _r(cin + " نص ج", "2026-11-25T10:00:00"),
    }
    assert duplicate_pairs(reps) == [{"a": "A", "b": "B", "signals": ["same_cin"]}]


def test_same_cin_needs_both_times():
    cin = "ب.ت.و 01234567"
    assert _pairs({"A": _r(cin + " أ", None), "B": _r(cin + " ب")}) == []


def test_citation_links_to_central_number():
    reps = {
        "110000-0001-120001": _r("حادث مرور أول"),
        "110000-0002-120002": _r("تبعا للإعلام عدد 120001 بتاريخ اليوم، توفي المصاب"),
    }
    assert duplicate_pairs(reps) == [
        {"a": "110000-0001-120001", "b": "110000-0002-120002", "signals": ["citation"]}
    ]


def test_citation_variants_and_several_numbers():
    text = "تبعا لاعلامنا عدد 120001 و الإشعار الفوري عدد 120003"
    assert find_citations(text) == {"120001", "120003"}


def test_citation_000000_and_self_ignored():
    assert find_citations("تبعا للإعلام عدد 000000") == set()
    assert _pairs({"110000-0001-120001": _r("تبعا للإعلام عدد 120001")}) == []


def test_several_signals_on_one_pair():
    text = "ب.ت.و 01234567 حادث"
    reps = {"A": _r(text), "B": _r(text, "2026-11-20T11:00:00")}
    assert duplicate_pairs(reps) == [{"a": "A", "b": "B", "signals": ["same_text", "same_cin"]}]


def test_empty_text_and_missing_time_do_not_crash():
    assert duplicate_pairs({"A": _r(None, None), "B": _r("", "2026-11-20T10:00:00"), "C": _r("", None)}) == []


def test_compare_with_groups():
    pairs = [
        {"a": "A", "b": "B", "signals": ["same_text"]},
        {"a": "C", "b": "D", "signals": ["same_cin"]},
        {"a": "F", "b": "G", "signals": ["citation"]},
    ]
    groups = {"A": "A", "B": "A", "C": "C", "D": "D", "E": "A", "F": "F"}  # G not processed
    out = compare_with_groups(pairs, groups)
    assert [(p["a"], p["b"]) for p in out["agreed"]] == [("A", "B")]
    assert [(p["a"], p["b"]) for p in out["missed"]] == [("C", "D"), ("F", "G")]
    assert out["merged_without_signal"] == [{"group_ref": "A", "reference": "E"}]
