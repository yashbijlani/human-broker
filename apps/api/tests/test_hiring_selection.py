"""Regression tests for hiring candidate selection (golden eval: evals/hiring_eval.py)."""

from app.agent.text import build_search_criteria, score_candidate_profile


def test_frame_terms_do_not_make_wrong_domain_senior_relevant():
    # Senior + engineer + years are frame/filter words, not trait evidence:
    # a senior Python engineer must not pass relevance for a Rust ask.
    wrong = score_candidate_profile(
        "senior Rust engineers in Berlin with 5+ years, must know Rust",
        "Senior Python engineer in Berlin. 6 years of experience in Python and Django.\n- Python\n- Django\n",
        candidate_structured={"skills": ["Python", "Django"], "location": "Berlin"},
    )
    assert wrong["query_relevant"] is False

    right = score_candidate_profile(
        "senior Rust engineers in Berlin with 5+ years, must know Rust",
        "Senior Rust engineer in Berlin. 6 years of experience in Rust and systems programming.\n- Rust\n- Tokio\n",
        candidate_structured={"skills": ["Rust", "Tokio"], "location": "Berlin"},
    )
    assert right["query_relevant"] is True


def test_queryplan_parses_hiring_filters():
    c = build_search_criteria("we are hiring senior remote Rust engineers in Berlin with 5+ years, must know Rust")
    assert c.intent_kind == "hiring"
    assert c.hiring_direction == "find_candidate"
    assert c.seniority == "senior"
    assert c.remote == "remote"
    assert c.location == "Berlin"
    assert c.min_years == 5
    assert c.must_skills
