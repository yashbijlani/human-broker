"""Location facts must not land in Interests & Curiosity; elicitation must not repeat itself.

Regression for the reported profile screenshot: "Based in Jakarta, Indonesia"
filed as an interest, and the canned "Quick one so I search well" opener
repeated verbatim on every elicitation.
"""

from types import SimpleNamespace

from app.agent.intents import elicitation_question
from app.agent.profile_view import build_profile_summary
from app.agent.wiki import hydrate_structured_from_markdown, repair_location_facts

MD = """# Yash Bijlani

> Systems engineer

## Summary
Systems engineer.

## Background & Skills

- Python

## Interests & Curiosity

- Reads books, especially Russian literature
- Watches movies
- Based in Jakarta, Indonesia
"""


def test_hydrate_skips_location_interest():
    _, _, data, _ = hydrate_structured_from_markdown(MD, {})
    interests = [i.lower() for i in data.interests]
    assert not any("based in jakarta" in i for i in interests)
    assert any("russian literature" in i for i in interests)


def test_repair_moves_location_to_summary():
    data = SimpleNamespace(
        interests=["Reads books", "Based in Jakarta, Indonesia"]
    )
    md, repaired = repair_location_facts(MD, data)
    assert repaired.interests == ["Reads books"]
    summary_part = md.split("## Background")[0]
    assert "Based in Jakarta, Indonesia." in summary_part
    interests_part = md.split("## Interests & Curiosity", 1)[1]
    assert "Based in" not in interests_part


def test_profile_summary_drops_location_from_interests():
    summary = build_profile_summary(MD, (), "Yash Bijlani", "Systems engineer")
    sections = {s["title"]: s["items"] for s in summary["sections"]}
    interests = sections.get("Interests & Curiosity", [])
    assert not any("based in" in i.lower() for i in interests)
    assert any("russian literature" in i.lower() for i in interests)
    assert "Based in Jakarta, Indonesia." in summary["summary"]


def _profile(version: int, structured: dict):
    return SimpleNamespace(
        structured_data=structured, profile_markdown="# Yash\n", version=version
    )


def test_elicitation_opener_rotates_by_version():
    empty = {}
    q0 = elicitation_question(None, _profile(0, empty), "hello")
    q1 = elicitation_question(None, _profile(1, empty), "hello")
    q2 = elicitation_question(None, _profile(2, empty), "hello")
    assert "where are you based" in q0.lower()
    assert q0 != q1 != q2
    assert "Quick one so I search well" not in q1
    assert "Quick one so I search well" not in q2


def test_elicitation_suppresses_recently_asked_fact():
    only_location_missing = {
        "location": "",
        "skills": ["Python"],
        "looking_for": ["friends"],
        "interests": ["books"],
    }
    result = elicitation_question(
        None,
        _profile(1, only_location_missing),
        "hello",
        recent_assistant_texts=["Where are you based?"],
    )
    assert result == ""


def test_elicitation_falls_through_to_unasked_fact():
    structured = {
        "location": "",
        "skills": ["Python"],
        "looking_for": [],
        "interests": ["books"],
    }
    result = elicitation_question(
        None,
        _profile(0, structured),
        "hello",
        recent_assistant_texts=["Where are you based?"],
    )
    assert "hoping to meet" in result.lower()
