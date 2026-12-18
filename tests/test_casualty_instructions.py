"""The model is told that only people count as dead or injured: «نفوق الجمل»
(a camel died) was read as 1 dead (report 220200-1062, November 2026)."""

from app.pipeline import build_extraction_prompt


def test_prompt_says_animals_never_count_as_dead_or_injured():
    prompt = build_extraction_prompt("x", "y")
    assert "الحيوانات" in prompt and "نفوق" in prompt
