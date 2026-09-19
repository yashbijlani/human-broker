import re
from app.domain.types import IntentType
from app.schemas.search import SearchIntent

CATEGORY_TERMS = {
    IntentType.DATING: ("dating", "romantic", "get along with"),
    IntentType.SERVICE: ("plumber", "electrician", "photographer", "service", "near me"),
    IntentType.INVESTING: ("investor", "investing", "angel", "funding"),
    IntentType.HIRING: ("hire", "recruit", "employee"),
    IntentType.FREELANCE: ("freelance", "contract", "3-week"),
    IntentType.COLLABORATION: ("collaborator", "help me build", "prototype"),
    IntentType.FRIENDSHIP: ("friend", "hang out"),
    IntentType.MENTORSHIP: ("mentor", "advice from"),
}
CAPABILITIES = ("plumbing", "computer vision", "ai infrastructure", "developer tools", "semiconductor manufacturing", "hardware", "design", "photography", "robotics", "saas", "chess", "metal", "guitar", "engineering")
ROLES = ("plumber", "electrician", "engineer", "designer", "investor", "founder", "photographer", "musician", "lawyer", "accountant", "marketer", "product manager", "recruiter")

class IntentParser:
    def parse(self, query: str) -> SearchIntent:
        q = query.lower().strip()
        # Category detection ignores explicitly negated roles (for example, "exclude recruiters").
        category_text = re.sub(r"(?:exclude|no)\s+[a-z -]+", "", q)
        intent_type = next((kind for kind, terms in CATEGORY_TERMS.items() if any(t in category_text for t in terms)), IntentType.EXPERTISE)
        capabilities = [term for term in CAPABILITIES if term in q]
        exclusions = [role for role in ROLES if f"exclude {role}" in q or f"no {role}" in q]
        roles = [term for term in ROLES if term in category_text and term not in exclusions]
        location = None
        location_match = re.search(r"(?:near|in|within \d+ ?km of) ([a-z][a-z ]+?)(?: who| that|,|$)", q)
        if location_match:
            location = location_match.group(1).strip().title()
        distance = None
        distance_match = re.search(r"within (\d+(?:\.\d+)?) ?km", q)
        if distance_match:
            distance = float(distance_match.group(1))
        budget = None
        budget_match = re.search(r"(?:under|max(?:imum)?|budget)\s*[₹$]?\s*(\d+(?:\.\d+)?)", q)
        if budget_match:
            budget = float(budget_match.group(1))
        availability = next((x for x in ("tomorrow", "this week", "weekend", "immediately") if x in q), None)
        return SearchIntent(intent_type=intent_type, target_person_types=roles, purpose=query, required_capabilities=capabilities, location=location, max_distance_km=distance, budget_max=budget, availability=availability, exclusions=exclusions, prefer_mutuals="mutual" in q or "second-degree" in q)

    def refine(self, current: SearchIntent, query: str) -> SearchIntent:
        update = self.parse(query)
        data = current.model_dump()
        for key, value in update.model_dump().items():
            if key == "intent_type" and value == IntentType.EXPERTISE:
                continue
            if value not in (None, [], False) and key != "purpose":
                data[key] = value
        data["purpose"] = f"{current.purpose}; refinement: {query}"
        return SearchIntent.model_validate(data)
