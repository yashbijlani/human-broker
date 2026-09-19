from enum import StrEnum

class IntentType(StrEnum):
    PROFESSIONAL = "professional"
    HIRING = "hiring"
    FREELANCE = "freelance"
    SERVICE = "service"
    BUSINESS = "business"
    INVESTING = "investing"
    COLLABORATION = "collaboration"
    MENTORSHIP = "mentorship"
    FRIENDSHIP = "friendship"
    DATING = "dating"
    INTEREST = "interest"
    EXPERTISE = "expertise"

class PolicyLevel(StrEnum):
    NOBODY = "nobody"
    MUTUALS = "mutuals"
    VERIFIED = "verified"
    EVERYONE = "everyone"

class VerificationLevel(StrEnum):
    UNVERIFIED = "unverified"
    EMAIL = "email_verified"
    IDENTITY = "identity_verified"
    PROFESSION = "profession_verified"
    ORGANIZATION = "organization_verified"

class FactSource(StrEnum):
    EXPLICIT = "explicit"
    OBSERVED = "observed"
    INFERRED = "inferred"
    EXTERNAL = "external"

class Visibility(StrEnum):
    PRIVATE = "private"
    PUBLIC = "public"
    PROFESSIONAL = "professional"
    SERVICE = "service"
    DATING = "dating"
    INTRODUCTION = "introduction"

class IntroductionStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    NEEDS_MORE_CONTEXT = "needs_more_context"
