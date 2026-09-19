from datetime import datetime, timezone
from app.domain.types import FactSource, Visibility
from app.schemas.person import EvidenceFact, PersonModelV1

class PersonModelBuilder:
    """Builds a model from facts; it never silently converts inferences to explicit claims."""
    def build(self, facts: list[EvidenceFact]) -> PersonModelV1:
        active = [f for f in facts if f.confidence >= .35]
        by_category: dict[str, list[EvidenceFact]] = {}
        for fact in active:
            by_category.setdefault(fact.category, []).append(fact)
        return PersonModelV1(
            summary="; ".join(f.value for f in active if f.category == "summary")[:1000],
            professional={"facts": [f.value for f in by_category.get("professional", [])]},
            interests=[f.value for f in by_category.get("interest", [])],
            goals=[f.value for f in by_category.get("goal", [])],
            preferences=[f.value for f in by_category.get("preference", [])],
            current_objectives=[f.value for f in by_category.get("objective", [])],
            experience_signals=[f.value for f in by_category.get("experience", [])],
            confidence={f.key: f.confidence for f in active},
        )

    def extract_fallback(self, text: str, source_ref: str) -> list[EvidenceFact]:
        facts = []
        for sentence in [s.strip() for s in text.replace("!", ".").split(".") if len(s.strip()) > 3][:12]:
            lower = sentence.lower()
            category = "interest" if any(x in lower for x in ("like", "love", "interested")) else "goal" if any(x in lower for x in ("want", "looking", "hope")) else "professional" if any(x in lower for x in ("work", "built", "engineer", "designer", "founder")) else "summary"
            visibility = Visibility.PROFESSIONAL if category == "professional" else Visibility.PRIVATE
            facts.append(EvidenceFact(key=f"onboarding.{category}", value=sentence, category=category, source_type=FactSource.EXPLICIT, source_ref=source_ref, confidence=.95, visibility=visibility, last_confirmed_at=datetime.now(timezone.utc)))
        return facts
