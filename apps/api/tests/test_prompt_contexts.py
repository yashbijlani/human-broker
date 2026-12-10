"""Prompt-context hardening: deterministic brevity and compact candidate facts."""

from app.agent.engine import _compact_candidate, _trim_sentences


def test_trim_sentences_caps_at_two_sentences():
    text = "First answer. Second detail. Third one nobody needs. Fourth either."
    assert _trim_sentences(text) == "First answer. Second detail."
    assert _trim_sentences(text, 1) == "First answer."
    assert _trim_sentences("Only one.") == "Only one."
    assert _trim_sentences("") == ""


def test_compact_candidate_carries_looking_for_but_not_raw_markdown():
    candidate = {
        "user_id": "u-1",
        "display_name": "Test Person",
        "headline": "Designer in Berlin",
        "profile_summary": "Builds calm software.",
        "gender": "woman",
        "profile_markdown": "FULL MARKDOWN MUST NOT LEAK",
        "structured": {
            "interests": ["jazz", "pottery"],
            "skills": ["rust"],
            "goals": ["ship v2"],
            "looking_for": ["cofounders", "climbing partners", "mentors"],
            "location": "Berlin",
        },
        "matched_terms": ["jazz"],
    }
    compact = _compact_candidate(candidate)
    assert compact["looking_for"] == ["cofounders", "climbing partners"]
    assert "profile_markdown" not in compact
    assert "FULL MARKDOWN" not in str(compact)
