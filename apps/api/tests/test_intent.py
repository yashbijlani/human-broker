from app.domain.types import IntentType
from app.services.intent import IntentParser

def test_extracts_service_constraints():
    value=IntentParser().parse("Find a plumber in central Bangalore available this week within 10km")
    assert value.intent_type == IntentType.SERVICE
    assert "plumber" in value.target_person_types
    assert value.max_distance_km == 10
    assert value.availability == "this week"

def test_refinement_preserves_intent():
    parser=IntentParser(); original=parser.parse("Find investors in AI infrastructure")
    refined=parser.refine(original, "Exclude recruiters and prefer mutual connections")
    assert refined.intent_type == IntentType.INVESTING
    assert "recruiter" in refined.exclusions
    assert refined.prefer_mutuals
