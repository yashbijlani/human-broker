"""The client projection must stay human-readable and free of wiki internals."""

from app.agent.profile_view import build_profile_summary

MARKDOWN = """# Maya Lin

> Systems engineer in Berlin.

## Summary
Systems engineer in Berlin building local-first agent memory.

## Background & Skills
- Rust and distributed systems engineering
- Local-first storage design

## Private Notes
- Salary expectations

## Wiki Log
- 2026-11-01 ingest: user mentioned Rust
"""


def test_hidden_sections_are_never_projected():
    summary = build_profile_summary(MARKDOWN, ["Private Notes", "Wiki Log"], "Maya Lin")
    titles = [section["title"] for section in summary["sections"]]
    assert "Private Notes" not in titles
    assert "Wiki Log" not in titles
    flat = str(summary)
    assert "Salary expectations" not in flat
    assert "ingest" not in flat


def test_projection_hides_markdown_structure():
    summary = build_profile_summary(MARKDOWN, [], "Maya Lin")
    flat = str(summary)
    assert "## " not in flat
    assert "# Maya Lin" not in flat
    assert ">" not in flat
    assert summary["display_name"] == "Maya Lin"
    assert summary["summary"].startswith("Systems engineer in Berlin")


def test_long_items_are_clipped_on_a_word_boundary():
    markdown = "## Summary\n- " + "alpha " * 80
    summary = build_profile_summary(markdown, [], "Maya Lin", max_item_len=40)
    item = summary["sections"][0]["items"][0]
    assert len(item) <= 40
    assert item.endswith("…")
    assert not item.endswith("alph…")


def test_section_and_item_caps_are_enforced():
    markdown = "\n".join(
        f"## Section {i}\n" + "\n".join(f"- item {j}" for j in range(20)) for i in range(12)
    )
    summary = build_profile_summary(markdown, [], "Maya Lin")
    assert len(summary["sections"]) == 8
    assert all(len(section["items"]) <= 8 for section in summary["sections"])


def test_empty_profile_projects_to_empty_sections():
    summary = build_profile_summary("", None, "Maya Lin")
    assert summary["sections"] == []
    assert summary["summary"] == ""


def test_summary_carries_gender_and_location_tags():
    from app.agent.profile_view import build_profile_summary

    md = "# X\n\n## Summary\n\nDesigner.\n\nGender: woman\n\n## Interests & Curiosity\n\n- pottery in Berlin\n"
    tagged = build_profile_summary(md, [], "X", "Designer")
    assert tagged["gender"] == "woman"
    assert tagged["location"] == "Berlin"
    # Age/attestation is a gate, never a displayed trait.
    assert "adult" not in tagged
    # Non-binary and other identities normalise to the single "other" tag value.
    assert build_profile_summary("# X\n\nGender: non-binary\n", [], "X")["gender"] == "other"
    # No stated gender -> no gender tag value.
    assert build_profile_summary("# X\n\n## Summary\n\nDesigner.\n", [], "X")["gender"] == ""


def test_default_member_headline_is_not_projected():
    md = "# Yash Bijlani\n\n## Summary\n\nSystems engineer.\n"
    summary = build_profile_summary(
        md,
        [],
        "Yash Bijlani",
        "Member on NameOne represented by yash-agent",
    )
    assert summary["headline"] == ""
    assert "represented by" not in str(summary)
