from dataclasses import dataclass
from uuid import UUID
from app.domain.types import IntentType, PolicyLevel, VerificationLevel

@dataclass(frozen=True)
class ActorContext:
    user_id: UUID
    verification: VerificationLevel = VerificationLevel.UNVERIFIED
    is_connected: bool = False
    has_mutual: bool = False
    is_blocked: bool = False
    has_message_grant: bool = False
    has_contact_grant: bool = False

@dataclass(frozen=True)
class PolicySnapshot:
    discoverability: PolicyLevel = PolicyLevel.EVERYONE
    search: PolicyLevel = PolicyLevel.EVERYONE
    professional: PolicyLevel = PolicyLevel.VERIFIED
    dating: PolicyLevel = PolicyLevel.NOBODY
    service: PolicyLevel = PolicyLevel.EVERYONE
    recruitment: PolicyLevel = PolicyLevel.VERIFIED
    business: PolicyLevel = PolicyLevel.VERIFIED
    unsolicited_dm: PolicyLevel = PolicyLevel.NOBODY
    contact_disclosure: PolicyLevel = PolicyLevel.NOBODY
    mutual_introductions: bool = True
    blocked_intents: tuple[str, ...] = ()

@dataclass(frozen=True)
class Decision:
    allowed: bool
    code: str

class PolicyEngine:
    """Pure, deterministic authority. AI output is never an input to policy decisions."""

    @staticmethod
    def _allows(level: PolicyLevel, actor: ActorContext) -> bool:
        if actor.is_blocked or level == PolicyLevel.NOBODY:
            return False
        if level == PolicyLevel.EVERYONE:
            return True
        if level == PolicyLevel.MUTUALS:
            return actor.is_connected or actor.has_mutual
        return actor.verification != VerificationLevel.UNVERIFIED

    def can_discover(self, actor: ActorContext, policy: PolicySnapshot) -> Decision:
        allowed = self._allows(policy.discoverability, actor) and self._allows(policy.search, actor)
        return Decision(allowed, "allowed" if allowed else "target_not_discoverable")

    def can_view_profile(self, actor: ActorContext, policy: PolicySnapshot) -> Decision:
        allowed = self._allows(policy.discoverability, actor)
        return Decision(allowed, "allowed" if allowed else "profile_private")

    def can_request_introduction(self, actor: ActorContext, policy: PolicySnapshot, intent: IntentType) -> Decision:
        if actor.is_blocked or intent.value in policy.blocked_intents:
            return Decision(False, "blocked_or_category_disabled")
        levels = {
            IntentType.DATING: policy.dating,
            IntentType.SERVICE: policy.service,
            IntentType.HIRING: policy.recruitment,
            IntentType.BUSINESS: policy.business,
            IntentType.INVESTING: policy.business,
        }
        level = levels.get(intent, policy.professional)
        allowed = self._allows(level, actor)
        if not allowed and policy.mutual_introductions and actor.has_mutual:
            allowed = True
        return Decision(allowed, "allowed" if allowed else "introduction_not_permitted")

    def can_send_message(self, actor: ActorContext, policy: PolicySnapshot) -> Decision:
        allowed = actor.has_message_grant or actor.is_connected or self._allows(policy.unsolicited_dm, actor)
        return Decision(allowed and not actor.is_blocked, "allowed" if allowed else "message_permission_required")

    def can_view_contact_info(self, actor: ActorContext, policy: PolicySnapshot) -> Decision:
        allowed = actor.has_contact_grant and self._allows(policy.contact_disclosure, actor)
        return Decision(allowed, "allowed" if allowed else "contact_information_private")

    def can_reveal_attribute(self, attribute_visibility: str, intent: IntentType) -> Decision:
        allowed = attribute_visibility == "public" or attribute_visibility == intent.value
        return Decision(allowed, "allowed" if allowed else "attribute_not_available_in_context")
