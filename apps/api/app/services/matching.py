import math, re
from dataclasses import dataclass
from uuid import UUID
from app.schemas.search import SearchIntent

@dataclass
class RetrievedCandidate:
    user_id: UUID
    display_name: str
    headline: str
    city: str | None
    document: str
    attributes: dict
    evidence: list[dict]
    has_mutual: bool = False
    verification: str = "unverified"

GENERIC_CAPABILITY_WORDS = {
    "ability", "background", "experience", "experienced", "expertise",
    "in", "interest", "interested", "investment", "investing", "knowledge", "skill", "skills", "work",
    "ai", "ml", "technology", "tech",
}


def tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", value.lower()))


def capability_matches(requirement: str, document: str) -> bool:
    """Match the substantive terms of an LLM-normalized capability.

    Models often return phrases such as "AI infrastructure investment" while
    profiles state "AI infrastructure" and encode investor status separately.
    Generic qualifier nouns must not turn that valid match into a false
    negative; every remaining substantive term is still a hard requirement.
    """
    required = tokens(requirement) - GENERIC_CAPABILITY_WORDS
    # If normalization leaves only generic qualifiers, role filtering carries
    # the hard requirement; the phrase must not eliminate every candidate.
    return not required or required.issubset(tokens(document))

class CandidateScorer:
    weights = {"semantic": .35, "capability": .30, "location": .12, "availability": .10, "relationship": .08, "verification": .05}

    def score(self, intent: SearchIntent, candidate: RetrievedCandidate) -> tuple[float, list[dict]] | None:
        text = candidate.document.lower()
        if any(ex.lower() in text for ex in intent.exclusions):
            return None
        if intent.target_person_types:
            role_tokens=set().union(*(tokens(role) - {"venture","capitalist"} for role in intent.target_person_types))
            if role_tokens and not any(role in tokens(text) for role in role_tokens):
                return None
        if intent.location and intent.location.lower() not in (candidate.city or "").lower() and intent.max_distance_km is not None:
            return None
        required = intent.required_capabilities
        if required and not all(capability_matches(cap, text) for cap in required):
            return None
        query_tokens, doc_tokens = tokens(intent.purpose), tokens(candidate.document)
        semantic = len(query_tokens & doc_tokens) / math.sqrt(max(1, len(query_tokens) * len(doc_tokens)))
        capability = 1.0 if required and all(capability_matches(x, text) for x in required) else (.4 if not required else 0)
        location = 1.0 if intent.location and intent.location.lower() in (candidate.city or "").lower() else .3
        availability = 1.0 if intent.availability and intent.availability in text else (.4 if not intent.availability else 0)
        relationship = 1.0 if candidate.has_mutual else 0
        verification = 1.0 if candidate.verification != "unverified" else 0
        values = locals()
        score = sum(self.weights[k] * values[k] for k in self.weights)
        evidence = [e for e in candidate.evidence if any(t in str(e["value"]).lower() for t in (required + list(query_tokens)))]
        return score, evidence[:4]

    def rank(self, intent: SearchIntent, candidates: list[RetrievedCandidate]) -> list[tuple[RetrievedCandidate, float, list[dict]]]:
        ranked = []
        for candidate in candidates:
            result = self.score(intent, candidate)
            if result:
                ranked.append((candidate, *result))
        return sorted(ranked, key=lambda row: row[1], reverse=True)

def grounded_reasons(evidence: list[dict]) -> list[str]:
    return [str(item["value"]) for item in evidence[:4]] or ["Their permitted profile is relevant to your request."]
