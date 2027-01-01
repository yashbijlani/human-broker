import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    LargeBinary,
    Boolean,
    text,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column
from app.core.config import get_settings
from app.models.base import Base, TimestampMixin, UUIDMixin

EMBEDDING_DIM = get_settings().embedding_dim


class User(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "users"
    # Unique constraints named as Postgres auto-names them in migration 0001.
    __table_args__ = (
        UniqueConstraint("email", name="users_email_key"),
        UniqueConstraint("agent_handle", name="users_agent_handle_key"),
    )
    email: Mapped[str] = mapped_column(String(320))
    password_hash: Mapped[str] = mapped_column(String(255), default="")
    display_name: Mapped[str] = mapped_column(String(120))
    agent_name: Mapped[str] = mapped_column(String(120))
    agent_handle: Mapped[str] = mapped_column(String(120))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    # Seeded background population (app/synthetic.py). Demo-adjacent but excluded from the
    # demo login picker so the four real demo personas stay easy to find.
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    incoming_filter_instruction: Mapped[str | None] = mapped_column(Text, nullable=True)
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Intent consent opt-ins (agent/intents.py). Recruiters may only reach candidates who
    # turned this on; dating introductions only reach people open to them. Off by default:
    # consent is never inferred from signup.
    open_to_recruiter_contact: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    dating_open: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Billing plan (Paddle-synced, core/billing.py). Free default; webhooks keep it current.
    plan: Mapped[str] = mapped_column(String(16), default="free", server_default="free")
    paddle_customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    paddle_subscription_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    subscription_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # Onboarding goals checklist (P1): chosen goals + when the checklist was first completed.
    onboarding_goals: Mapped[list] = mapped_column(JSONB, default=list)
    onboarding_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # First-party/operator accounts can exceed the daily outreach ceiling. The ceiling still
    # protects the model budget and other accounts.
    unlimited_outreach: Mapped[bool] = mapped_column(Boolean, default=False)
    # Optional contact detail shared only after both sides agree to connect.
    contact_note: Mapped[str | None] = mapped_column(String(240), nullable=True)
    # Age assurance: self-attested date of birth, checked at signup.
    date_of_birth: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    adult_attested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Local accounts must confirm their mailbox before they can reach anyone.
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    incoming_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outgoing_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Supabase's `sub` for accounts that authenticate through Supabase Auth. Local accounts
    # (password signup, demo seeding) leave this NULL and are keyed by `id` alone.
    auth_subject: Mapped[str | None] = mapped_column(
        String(128), unique=True, index=True, nullable=True
    )
    # Bumped whenever the uploaded avatar changes, so the public URL can be cached forever.
    avatar_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Bumped on password reset; local JWTs carry it, so a reset revokes prior sessions.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class UserAvatar(Base):
    """Uploaded profile picture, one per account.

    Bytes live in Postgres because the free tiers in use have no object storage; the row is
    small (the client downscales, the API enforces a ceiling) and is served from a public,
    cacheable endpoint keyed by `User.avatar_version`.
    """

    __tablename__ = "user_avatars"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    content_type: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DeletedIdentity(Base):
    """Tombstone written on account deletion.

    Supabase keeps issuing valid tokens for a deleted identity, so without this the next
    request would silently re-provision an empty account with the same id. Local accounts are
    already protected by the `iss` marker on their tokens; this closes the external path.
    """

    __tablename__ = "deleted_identities"
    subject: Mapped[str] = mapped_column(String(128), primary_key=True)
    # SHA-256 of the normalised email: enough to refuse re-provisioning without keeping PII.
    email_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Profile(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "profiles"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    display_name: Mapped[str] = mapped_column(String(120))
    headline: Mapped[str] = mapped_column(String(240), default="")
    profile_markdown: Mapped[str] = mapped_column(Text, default="")
    wiki_log: Mapped[str] = mapped_column(Text, default="")
    structured_data: Mapped[dict] = mapped_column(JSONB, default=dict)
    profile_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    profile_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Markdown section headings the user has chosen not to share with other agents.
    hidden_sections: Mapped[list] = mapped_column(JSONB, default=list)
    # Typed professional facts (resume import / explicit fields). Additive + nullable:
    # unknowns pass hard filters; peer/dating profiles simply leave these blank.
    seniority: Mapped[str | None] = mapped_column(String(32), nullable=True)
    remote_preference: Mapped[str | None] = mapped_column(String(32), nullable=True)
    availability: Mapped[str | None] = mapped_column(String(32), nullable=True)
    comp_expectation: Mapped[str | None] = mapped_column(String(120), nullable=True)
    work_authorization: Mapped[str | None] = mapped_column(String(120), nullable=True)
    years_experience: Mapped[int | None] = mapped_column(Integer, nullable=True)
    primary_role: Mapped[str | None] = mapped_column(String(120), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    # Generated in Postgres so lexical recall is an index scan instead of a per-row
    # `to_tsvector()` over every profile. See migration 0007.
    search_vector: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('simple', coalesce(headline, '') || ' ' || coalesce(profile_markdown, ''))",
            persisted=True,
        ),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint("user_id", name="profiles_user_id_key"),
        Index("ix_profiles_search_vector", "search_vector", postgresql_using="gin"),
        Index("ix_profiles_updated_at", text("updated_at DESC")),
    )


class SavedSearch(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "saved_searches"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120), default="")
    query_text: Mapped[str] = mapped_column(Text, default="")
    criteria: Mapped[dict] = mapped_column(JSONB, default=dict)
    intent_kind: Mapped[str] = mapped_column(String(24), default="peer")
    last_result_ids: Mapped[list] = mapped_column(JSONB, default=list)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    alerts_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    last_alerted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AgentMessage(UUIDMixin, Base):
    __tablename__ = "agent_messages"
    __table_args__ = (
        Index("ix_agent_messages_user_created", "user_id", "created_at"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


# A draft waits for the human, not just for a first profile approval. Existing rows from
# before that change used the longer name; the migration rewrites them.
PENDING_OUTREACH_STATUS = "awaiting_approval"


class PendingOutreach(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "pending_outreaches"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    search_intent: Mapped[str] = mapped_column(Text)
    search_criteria: Mapped[dict] = mapped_column(JSONB, default=dict)
    selected_candidates: Mapped[list] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(
        String(40), default=PENDING_OUTREACH_STATUS, index=True
    )


class IntroductionRequest(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "introduction_requests"
    sender_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    recipient_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    sender_name: Mapped[str] = mapped_column(String(120))
    sender_agent_handle: Mapped[str] = mapped_column(String(120))
    recipient_name: Mapped[str] = mapped_column(String(120))
    recipient_agent_handle: Mapped[str] = mapped_column(String(120))
    search_intent: Mapped[str] = mapped_column(Text)
    search_criteria: Mapped[dict] = mapped_column(JSONB, default=dict)
    sender_profile_md: Mapped[str] = mapped_column(Text)
    # Client-safe snapshot of what the recipient's human is allowed to see.
    sender_profile_summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    # The same, for the other direction: lets the sender click the person they reached out to.
    recipient_profile_summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    sender_reason: Mapped[str] = mapped_column(Text)
    sender_match_score: Mapped[int] = mapped_column(Integer, default=80)
    compatibility_score: Mapped[int] = mapped_column(Integer, default=80, index=True)
    compatibility_explanation: Mapped[str] = mapped_column(Text)
    compatibility_breakdown: Mapped[dict] = mapped_column(JSONB, default=dict)
    # provisional: deterministic score shown immediately; evaluated: recipient's agent scored it.
    compatibility_status: Mapped[str] = mapped_column(String(20), default="evaluated")
    agent_rank: Mapped[int] = mapped_column(Integer, default=1, index=True)
    agent_custom_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    matches_active_filter: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Feedback loop: one-tap reason on decline, post-acceptance outcome from either side.
    decline_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    outcome_feedback: Mapped[str | None] = mapped_column(String(24), nullable=True)
    outcome_feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Declared to match migrations 0001/0004/0015 exactly (alembic check-clean).
    __table_args__ = (
        Index(
            "uq_pending_intro_pair",
            "sender_id",
            "recipient_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_intro_sender", "sender_id", text("created_at DESC")),
        Index(
            "ix_intro_recipient",
            "recipient_id",
            "agent_rank",
            text("compatibility_score DESC"),
        ),
    )


class Block(UUIDMixin, Base):
    __tablename__ = "blocks"
    blocker_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    blocked_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    __table_args__ = (
        UniqueConstraint("blocker_id", "blocked_id", name="uq_blocks_pair"),
        Index("ix_blocks_blocker", "blocker_id"),
        Index("ix_blocks_blocked", "blocked_id"),
    )


class Report(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "reports"
    reporter_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    subject_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    reason: Mapped[str] = mapped_column(String(80))
    details: Mapped[str] = mapped_column(Text, default="")
    # Optional message context, frozen at report time so evidence survives.
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversation_messages.id", ondelete="SET NULL"), nullable=True
    )
    body_snapshot: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="open")
    __table_args__ = (Index("ix_reports_status", "status", text("created_at DESC")),)


class IdempotencyKey(UUIDMixin, Base):
    __tablename__ = "idempotency_keys"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    endpoint: Mapped[str] = mapped_column(String(120))
    key: Mapped[str] = mapped_column(String(200))
    status_code: Mapped[int] = mapped_column(Integer, default=200)
    response: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    __table_args__ = (
        UniqueConstraint("user_id", "endpoint", "key", name="uq_idempotency_user_endpoint_key"),
        Index("ix_idempotency_lookup", "user_id", "endpoint", "key"),
    )


class ProfileEmbedding(Base):
    __tablename__ = "profile_embeddings"
    __table_args__ = (
        Index(
            "ix_profile_embeddings_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(String(120), default="")
    dim: Mapped[int] = mapped_column(Integer, default=EMBEDDING_DIM)
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    # Fixed dimension keeps the HNSW index usable; a provider returning another dimension is
    # skipped rather than corrupting the column.
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AIInvocation(UUIDMixin, Base):
    __tablename__ = "ai_invocations"
    __table_args__ = (
        Index("ix_ai_invocations_user_created", "user_id", "created_at"),
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    request_id: Mapped[str | None] = mapped_column(String(80), index=True, nullable=True)
    provider: Mapped[str] = mapped_column(String(60))
    model: Mapped[str] = mapped_column(String(120))
    operation: Mapped[str] = mapped_column(String(80), index=True)
    latency_ms: Mapped[int] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Conversation(UUIDMixin, TimestampMixin, Base):
    """One thread per accepted introduction. The pair is stored in a fixed order."""

    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("user_a_id", "user_b_id", name="uq_conversations_pair"),
    )
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("introduction_requests.id", ondelete="CASCADE"), unique=True, index=True
    )
    user_a_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    user_b_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    last_message_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


class ConversationMessage(UUIDMixin, Base):
    __tablename__ = "conversation_messages"
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    sender_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class SearchEvent(UUIDMixin, Base):
    """Audit row for one discovery search (P0.3). Raw query is never stored — hash only."""

    __tablename__ = "search_events"
    __table_args__ = (
        Index("ix_search_events_user_created", "user_id", text("created_at DESC")),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    intent_kind: Mapped[str] = mapped_column(String(24), default="peer")
    hiring_direction: Mapped[str] = mapped_column(String(24), default="")
    query_hash: Mapped[str] = mapped_column(String(64))
    result_count: Mapped[int] = mapped_column(Integer, default=0)
    result_user_ids: Mapped[list] = mapped_column(JSONB, default=list)
    funnel: Mapped[dict] = mapped_column(JSONB, default=dict)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class ProfileImpression(UUIDMixin, Base):
    """One surfaced candidate in one search (P0.3). Powers the owner's 'who found me' view."""

    __tablename__ = "profile_impressions"
    __table_args__ = (
        Index(
            "ix_impressions_profile_created",
            "profile_user_id",
            text("created_at DESC"),
        ),
    )
    viewer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    profile_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    search_event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("search_events.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class EmailToken(UUIDMixin, Base):
    """Single-use tokens for mailbox verification and password reset.

    Only a SHA-256 of the token is stored, so a database read cannot be replayed as a link.
    """

    __tablename__ = "email_tokens"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_email_tokens_token_hash"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    purpose: Mapped[str] = mapped_column(String(20), index=True)
    token_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

class UsageCounter(Base):
    """Atomic per-user quota state (daily searches/intros/calls, rolling-30d tokens).

    One row per user so quota checks are a single-row lock instead of aggregate scans
    over the audit tables. Windows reset lazily when read/written.
    """

    __tablename__ = "usage_counters"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    day_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    month_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    searches_used: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    intros_used: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    calls_used: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    daily_tokens_used: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )
    monthly_tokens_used: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PushSubscription(UUIDMixin, TimestampMixin, Base):
    """One browser Web Push subscription per (user, browser endpoint)."""

    __tablename__ = "push_subscriptions"
    __table_args__ = (
        UniqueConstraint("endpoint", name="push_subscriptions_endpoint_key"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    p256dh: Mapped[str] = mapped_column(Text, nullable=False)
    auth: Mapped[str] = mapped_column(Text, nullable=False)
