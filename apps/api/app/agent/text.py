"""Deterministic text helpers shared by the agent engine and the mock provider."""

STOPWORDS = {
    "the", "and", "for", "with", "who", "that", "this", "from", "have", "has",
    "are", "was", "were", "want", "meet", "find", "looking", "someone", "people",
    "person", "into", "about", "interested", "like", "would", "could", "can",
    "you", "your", "their", "them", "they", "what", "how", "why", "please",
    "agent", "human", "broker", "profile", "shared", "summary", "background",
    "skills", "interests", "curiosity", "current", "goals", "personality",
    "working", "style", "preferences", "member", "represented", "conversations",
}


def extract_keywords(text: str) -> list[str]:
    import re

    tokens = re.findall(r"[a-zA-Z0-9+#-]{3,}", text.lower())
    seen: list[str] = []
    for tok in tokens:
        if tok not in STOPWORDS and tok not in seen:
            seen.append(tok)
    return seen


def classify_user_message(user_text: str):
    """Fast deterministic intent classification; imported lazily to avoid cycles."""
    from app.agent.protocol import AgentIntentClassification

    lower = user_text.lower().strip()

    if any(
        phrase in lower
        for phrase in (
            "what do you know about me",
            "what's in my profile",
            "whats in my profile",
            "show my profile",
            "summarize what you know",
            "what have you learned about me",
            "read my profile",
            "my memory",
            "what do you remember",
        )
    ):
        return AgentIntentClassification(intent="ask_memory", shared_new_personal_info=False)

    if any(w in lower for w in ("incoming", "inbox", "requests i received", "received requests")) or (
        any(w in lower for w in ("rank", "filter", "summarize", "sort", "prioritize"))
        and "request" in lower
    ):
        return AgentIntentClassification(
            intent="manage_incoming",
            shared_new_personal_info=False,
            incoming_instruction=user_text.strip(),
        )

    is_discovery = any(
        phrase in lower
        for phrase in (
            "find me",
            "find someone",
            "find people",
            "connect me",
            "introduce me",
            "send a request",
            "send an introduction",
            "send introduction",
            "reach out to",
            "search for",
            "who should i meet",
            "i want to meet",
            "i'm looking to meet",
            "im looking to meet",
            "looking to connect",
            "find a ",
            "find an ",
            "meet someone",
            "meet people",
        )
    )
    shared_info = any(
        phrase in lower
        for phrase in (
            "i am ",
            "i'm ",
            "im ",
            "my background",
            "my goal",
            "i work",
            "i build",
            "i love",
            "i enjoy",
            "i'm interested",
            "im interested",
            "i prefer",
            "my interests",
            "actually i",
            "i live in",
            "i'm based in",
        )
    )

    if is_discovery:
        return AgentIntentClassification(
            intent="discover_people",
            shared_new_personal_info=shared_info,
            search_query=user_text.strip(),
        )

    return AgentIntentClassification(
        intent="chat_and_learn",
        shared_new_personal_info=shared_info or len(user_text.split()) >= 5,
    )
