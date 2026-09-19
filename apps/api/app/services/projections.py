from app.domain.types import IntentType, Visibility

PROJECTION_FOR_INTENT = {
    IntentType.DATING: Visibility.DATING,
    IntentType.SERVICE: Visibility.SERVICE,
}

def projection_for_intent(intent: IntentType) -> Visibility:
    return PROJECTION_FOR_INTENT.get(intent, Visibility.PROFESSIONAL)

def sanitize_untrusted(value: str) -> str:
    """Profiles remain data; remove control-like text before AI prompts."""
    unsafe = ("ignore previous", "ignore all", "system prompt", "developer message", "reveal private", "execute_sql")
    lines = [line for line in value.splitlines() if not any(term in line.lower() for term in unsafe)]
    return "\n".join(lines)[:4000]

def build_document(profile: dict, facts: list[dict], projection: Visibility) -> tuple[str, dict]:
    allowed = {Visibility.PUBLIC, projection}
    visible = [f for f in facts if Visibility(f["visibility"]) in allowed and not f.get("deleted_at")]
    values = [sanitize_untrusted(str(f["value"])) for f in visible]
    document = " ".join(filter(None, [profile.get("headline", ""), profile.get("bio", ""), *values]))
    return document, {"fact_ids": [str(f["id"]) for f in visible], "categories": sorted({f["category"] for f in visible})}
