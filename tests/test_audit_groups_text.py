"""audit_groups --text: each report's time and first characters. Pure: no
database. Made-up data only."""

from app.audit_groups import text_lines


def test_text_lines_in_asked_order_cut_and_on_one_line():
    found = {"B-1": ("2026-10-12T09:00:00", "سطر\nثان " + "x" * 400), "A-1": ("2026-10-11T08:00:00", None)}
    lines = text_lines(["A-1", "B-1", "C-1"], found, width=20)
    assert lines == [
        "A-1  2026-10-11T08:00:00",
        "    ",
        "B-1  2026-10-12T09:00:00",
        "    سطر ثان " + "x" * 12,
        "C-1  not found",
    ]
