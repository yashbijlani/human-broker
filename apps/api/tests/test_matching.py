from uuid import uuid4
from app.services.intent import IntentParser
from app.services.matching import CandidateScorer, RetrievedCandidate, grounded_reasons

def candidate(text): return RetrievedCandidate(uuid4(), "Rina", "CV engineer", "Bangalore", text, {}, [{"id":uuid4(),"value":"Built real-time computer vision systems","source_type":"explicit"}])
def test_hard_constraint_excludes_false_positive():
    intent=IntentParser().parse("Find an engineer with computer vision experience")
    assert CandidateScorer().score(intent, candidate("backend engineering and databases")) is None

def test_normalized_capability_keeps_substantive_hard_constraint():
    intent=IntentParser().parse("Find an investor in AI infrastructure")
    intent.required_capabilities=["AI infrastructure investment"]
    assert CandidateScorer().score(intent,candidate("angel investor AI infrastructure developer tools")) is not None
    intent.required_capabilities=["interest in AI infrastructure"]
    assert CandidateScorer().score(intent,candidate("angel investor AI infrastructure developer tools")) is not None


def test_explanations_only_use_evidence():
    item=candidate("engineer computer vision")
    _, evidence=CandidateScorer().score(IntentParser().parse("computer vision engineer"), item)
    assert grounded_reasons(evidence) == ["Built real-time computer vision systems"]
