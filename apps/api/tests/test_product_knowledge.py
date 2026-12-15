"""Product-knowledge routing regressions (from real user screenshots).

"what are your usecases" and "so can you find jobs for me?" both drew the canned
out-of-scope refusal because the deterministic phrases missed and the classifier
prompt knew nothing about hiring or product questions.
"""

from app.agent.intents import classify_search_intent
from app.agent.text import classify_user_message


def _intent(text: str) -> str:
    return classify_user_message(text).intent


def test_usecases_one_word_is_capabilities():
    assert _intent("what are your usecases") == "capabilities"
    assert _intent("what are your use cases?") == "capabilities"
    assert _intent("how does this app work") in {"capabilities", "chat_and_learn"}


def test_find_jobs_for_me_is_discovery_hiring_find_job():
    assert _intent("so can you find jobs for me?") == "discover_people"
    assert _intent("can you find jobs for me") == "discover_people"
    assert _intent("looking for jobs in Berlin") == "discover_people"
    assert classify_search_intent("so can you find jobs for me?") == ("hiring", "find_job")
    assert classify_search_intent("find candidates for a rust role") == ("hiring", "find_candidate")


def test_product_howto_questions_are_not_out_of_scope():
    for q in (
        "how do i turn on dating introductions",
        "where is the recruiter contact setting?",
        "is nameone free?",
        "how much does it cost?",
        "can recruiters contact me?",
        "how does the matching work?",
        "what does auto-send do?",
        "can my agent send introductions without asking me?",
        "quick question: can my agent send introductions without asking me?",
        "who can see my profile",
    ):
        assert _intent(q) == "chat_and_learn", q


def test_memory_variants():
    assert _intent("tell me everything you know about me") == "ask_memory"
    assert _intent("show me what you know") == "ask_memory"


def test_world_questions_stay_out_of_scope():
    assert _intent("tell me about France geography") == "out_of_scope"
    assert _intent("can you tell me about Japan geography?") == "out_of_scope"
    assert _intent("what is the capital of France") == "out_of_scope"
