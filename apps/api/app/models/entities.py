import uuid
from datetime import date, datetime
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Enum, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from pgvector.sqlalchemy import Vector
from app.domain.types import FactSource, IntroductionStatus, IntentType, PolicyLevel, VerificationLevel, Visibility
from app.models.base import Base, TimestampMixin, UUIDMixin

class User(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(30), default="active")
    verification_level: Mapped[VerificationLevel] = mapped_column(Enum(VerificationLevel), default=VerificationLevel.UNVERIFIED)

class Profile(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "profiles"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(100))
    headline: Mapped[str] = mapped_column(String(240), default="")
    bio: Mapped[str] = mapped_column(Text, default="")
    city: Mapped[str | None] = mapped_column(String(120))
    country: Mapped[str | None] = mapped_column(String(2))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    public_attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    contact_email: Mapped[str | None] = mapped_column(String(320))
    contact_phone: Mapped[str | None] = mapped_column(String(40))

class PersonModel(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "person_models"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    professional: Mapped[dict] = mapped_column(JSONB, default=dict)
    goals: Mapped[list] = mapped_column(JSONB, default=list)
    preferences: Mapped[list] = mapped_column(JSONB, default=list)
    current_context: Mapped[dict] = mapped_column(JSONB, default=dict)
    communication_preferences: Mapped[dict] = mapped_column(JSONB, default=dict)
    relationship_preferences: Mapped[dict] = mapped_column(JSONB, default=dict)
    confidence: Mapped[dict] = mapped_column(JSONB, default=dict)
    model_version: Mapped[str] = mapped_column(String(20), default="1.0")

class PersonFact(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "person_facts"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(120), index=True)
    value: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(60), index=True)
    source_type: Mapped[FactSource] = mapped_column(Enum(FactSource))
    source_ref: Mapped[str | None] = mapped_column(String(255))
    confidence: Mapped[float] = mapped_column(Float)
    visibility: Mapped[Visibility] = mapped_column(Enum(Visibility), index=True)
    last_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (CheckConstraint("confidence >= 0 AND confidence <= 1", name="fact_confidence"),)

class InteractionPolicy(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "interaction_policies"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    profile_discoverability: Mapped[PolicyLevel] = mapped_column(Enum(PolicyLevel), default=PolicyLevel.EVERYONE)
    search: Mapped[PolicyLevel] = mapped_column(Enum(PolicyLevel), default=PolicyLevel.EVERYONE)
    professional_introductions: Mapped[PolicyLevel] = mapped_column(Enum(PolicyLevel), default=PolicyLevel.VERIFIED)
    dating_introductions: Mapped[PolicyLevel] = mapped_column(Enum(PolicyLevel), default=PolicyLevel.NOBODY)
    service_inquiries: Mapped[PolicyLevel] = mapped_column(Enum(PolicyLevel), default=PolicyLevel.EVERYONE)
    recruitment_inquiries: Mapped[PolicyLevel] = mapped_column(Enum(PolicyLevel), default=PolicyLevel.VERIFIED)
    business_inquiries: Mapped[PolicyLevel] = mapped_column(Enum(PolicyLevel), default=PolicyLevel.VERIFIED)
    unsolicited_dms: Mapped[PolicyLevel] = mapped_column(Enum(PolicyLevel), default=PolicyLevel.NOBODY)
    mutual_connection_introductions: Mapped[bool] = mapped_column(Boolean, default=True)
    contact_information_disclosure: Mapped[PolicyLevel] = mapped_column(Enum(PolicyLevel), default=PolicyLevel.NOBODY)
    blocked_intent_types: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)

class Relationship(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "relationships"
    from_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    to_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    relationship_type: Mapped[str] = mapped_column(String(30), index=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    __table_args__ = (UniqueConstraint("from_user_id", "to_user_id", "relationship_type"),)

class PrivacyGrant(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "privacy_grants"
    grantor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    grantee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    resource: Mapped[str] = mapped_column(String(80))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class SearchProjection(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "search_projections"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    projection_type: Mapped[Visibility] = mapped_column(Enum(Visibility), index=True)
    document: Mapped[str] = mapped_column(Text)
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(64))
    __table_args__ = (
        UniqueConstraint("user_id", "projection_type"),
        # A textual expression avoids SQLAlchemy treating the regconfig as an
        # unrenderable bound parameter while compiling CREATE INDEX.
        Index(
            "ix_projection_document_fts",
            text("to_tsvector('english'::regconfig, document)"),
            postgresql_using="gin",
        ),
        Index(
            "ix_projection_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

class SearchSession(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "search_sessions"
    requester_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    raw_query: Mapped[str] = mapped_column(Text)
    intent: Mapped[dict] = mapped_column(JSONB)
    ordered_candidate_ids: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)

class BrokerSession(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "broker_sessions"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160), default="New conversation")
    state: Mapped[dict] = mapped_column(JSONB, default=dict)
    messages: Mapped[list] = mapped_column(JSONB, default=list)

class MemoryItem(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "memory_items"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    content: Mapped[str] = mapped_column(Text)
    memory_type: Mapped[str] = mapped_column(String(30), index=True)
    source: Mapped[str] = mapped_column(String(80))
    source_ref: Mapped[str | None] = mapped_column(String(255))
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    visibility: Mapped[Visibility] = mapped_column(Enum(Visibility), default=Visibility.PRIVATE)
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)

class AIInvocation(UUIDMixin, Base):
    __tablename__ = "ai_invocations"
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    request_id: Mapped[str | None] = mapped_column(String(80), index=True)
    provider: Mapped[str] = mapped_column(String(60))
    model: Mapped[str] = mapped_column(String(120))
    operation: Mapped[str] = mapped_column(String(80), index=True)
    latency_ms: Mapped[int] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    success: Mapped[bool] = mapped_column(Boolean)
    error_code: Mapped[str | None] = mapped_column(String(80))
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

class Introduction(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "introductions"
    requester_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    target_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    intent_type: Mapped[IntentType] = mapped_column(Enum(IntentType))
    requester_context: Mapped[str] = mapped_column(Text)
    proposed_message: Mapped[str] = mapped_column(Text)
    status: Mapped[IntroductionStatus] = mapped_column(Enum(IntroductionStatus), default=IntroductionStatus.PENDING, index=True)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class Conversation(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "conversations"
    kind: Mapped[str] = mapped_column(String(30), default="dm")
    introduction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("introductions.id"), unique=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)

class ConversationMember(UUIDMixin, Base):
    __tablename__ = "conversation_members"
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    muted: Mapped[bool] = mapped_column(Boolean, default=False)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("conversation_id", "user_id"),)

class Message(UUIDMixin, Base):
    __tablename__ = "messages"
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    sender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="sent")
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

class OnboardingConversation(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "onboarding_conversations"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    messages: Mapped[list] = mapped_column(JSONB, default=list)
    state: Mapped[str] = mapped_column(String(30), default="active")

class ReputationEvent(UUIDMixin, Base):
    __tablename__ = "reputation_events"
    subject_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    actor_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    introduction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("introductions.id"))
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    context: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

class Block(UUIDMixin, Base):
    __tablename__ = "blocks"
    blocker_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    blocked_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (UniqueConstraint("blocker_id", "blocked_id"),)

class Report(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "reports"
    reporter_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    subject_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    reason: Mapped[str] = mapped_column(String(80))
    details: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="open")

class ProductEvent(UUIDMixin, Base):
    __tablename__ = "product_events"
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    properties: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
