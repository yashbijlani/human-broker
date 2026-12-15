"""Wave-2 routing regressions: realistic typing (fragments, typos, probes, follow-ups)."""

from app.agent.text import classify_user_message, is_search_refinement


def _intent(text: str) -> str:
    return classify_user_message(text).intent


def test_fragment_discovery_without_verbs():
    for text in (
        "chess partners in London?",
        "badminton partner London??",
        "anyone for trail running tonight?",
        "need a pottery buddy tomorrow",
        "looking trail running friends near Amsterdam",
        "no dating please, just pottery partners in Zurich",
        "I need to hrie a sql developer",
        "find peoople into vinyl",
        "who is up for salsa dancing tonight?",
        "hiring data scientists??",
    ):
        assert _intent(text) == "discover_people", text


def test_memory_probes_are_conversational_not_dumps_or_refusals():
    for text in (
        "did i mention my kids",
        "what language do i speak",
        "have i told you my age",
        "what did you just say?",
        "seriously where are the matches",
    ):
        result = classify_user_message(text)
        assert result.intent == "chat_and_learn", text
        assert result.deterministic, text
    # Whole-profile asks stay ask_memory.
    assert _intent("what do you remember about me?") == "ask_memory"


def test_self_introductions_learn_instead_of_dispatching():
    for text in (
        "hey so i'm Jonas, frontend developer based in Berlin. looking to meet people into climate tech",
        "Cv: teacher with 6 yrs experience, based Lisbon, open to new oppurtunities",
        "actually i moved to London last month, update that",
        "don't match me with men, women only please",
    ):
        result = classify_user_message(text)
        assert result.intent == "chat_and_learn", text
        assert result.deterministic, text


def test_product_questions_with_new_anchors():
    for text in (
        "are you better than tinder?",
        "is there a premium plan?",
        "do you have dark mode?",
        "how is this different from linkedin?",
        "does this work for finding investors?",
    ):
        assert _intent(text) in ("chat_and_learn", "capabilities"), text


def test_search_refinement_shapes():
    for text in ("and in Denver?", "only ones near me please", "remote roles only", "actually just in Austin area"):
        assert is_search_refinement(text), text
    for text in ("in simple words please", "don't match me with men", "find me climbing partners"):
        assert not is_search_refinement(text), text


def test_world_questions_stay_out_of_scope():
    assert _intent("What happens in Dune?") == "out_of_scope"
    assert _intent("tell me about France") == "out_of_scope"
