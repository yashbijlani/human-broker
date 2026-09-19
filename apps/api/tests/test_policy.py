from uuid import uuid4
from app.domain.policy import ActorContext, PolicyEngine, PolicySnapshot
from app.domain.types import IntentType, PolicyLevel, VerificationLevel

def test_discoverable_does_not_expose_contact():
    engine=PolicyEngine(); actor=ActorContext(uuid4(), VerificationLevel.EMAIL); policy=PolicySnapshot(discoverability=PolicyLevel.EVERYONE, contact_disclosure=PolicyLevel.NOBODY)
    assert engine.can_discover(actor, policy).allowed
    assert not engine.can_view_contact_info(actor, policy).allowed

def test_restrictive_prominent_user_denies_cold_dm():
    decision=PolicyEngine().can_send_message(ActorContext(uuid4()), PolicySnapshot(unsolicited_dm=PolicyLevel.NOBODY))
    assert not decision.allowed

def test_mutual_can_request_constrained_intro():
    policy=PolicySnapshot(professional=PolicyLevel.NOBODY, mutual_introductions=True)
    assert PolicyEngine().can_request_introduction(ActorContext(uuid4(), has_mutual=True), policy, IntentType.PROFESSIONAL).allowed

def test_dating_is_independent_from_professional():
    policy=PolicySnapshot(professional=PolicyLevel.EVERYONE, dating=PolicyLevel.NOBODY)
    actor=ActorContext(uuid4())
    assert PolicyEngine().can_request_introduction(actor, policy, IntentType.PROFESSIONAL).allowed
    assert not PolicyEngine().can_request_introduction(actor, policy, IntentType.DATING).allowed
