from functools import lru_cache
from pathlib import Path
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_HERE = Path(__file__).resolve()
# Repo root when running from a checkout; "/" (no .env present) inside a container image,
# where configuration arrives through environment variables.
ROOT_DIR = _HERE.parents[4] if len(_HERE.parents) > 4 else _HERE.parents[-1]
ROOT_ENV = ROOT_DIR / ".env"


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://human:human@localhost:5433/human_broker"
    supabase_db_url: str = ""
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""
    jwt_secret: str = ""

    # LLM configuration (configurable via LLM_* or AI_* env variables)
    llm_provider: str = ""
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""

    ai_provider: str = "opencode_go"
    ai_base_url: str = "https://opencode.ai/zen/go/v1"
    ai_api_key: str = ""
    ai_reasoning_model: str = "glm-5.3-flash"
    # Plain chat replies only. Structured calls keep the reasoning model: the fast model
    # spent ~500 reasoning tokens on a one-word classification and got it wrong.
    ai_fast_model: str = "muse-ember-1.1"
    ai_embedding_model: str = "text-embedding-3-small"
    # Embeddings are not routed on /zen/go/v1 (404); the Go inference gateway serves them.
    # Verified live: POST {ai_embedding_base_url}/embeddings with the Go key works, dim 1536.
    ai_embedding_base_url: str = "https://opencode.ai/inference/go/openai/v1"
    ai_embedding_api_key: str = ""
    ai_evaluator_model: str = "muse-ember-1.1"
    llm_fallback_to_mock: bool = False

    # Semantic recall (pgvector). Embeddings are optional: when the provider has no embedding
    # model or the table is unavailable, discovery falls back to lexical retrieval alone.
    embedding_recall_enabled: bool = True
    embedding_dim: int = 1536
    embedding_recall_limit: int = 50
    embedding_min_similarity: float = 0.05
    embedding_backfill_on_search: int = 0
    embedding_batch_size: int = 32
    # Periodic embedding-coverage sweep (worker job): backfills profiles that
    # never got an embedding (e.g. written before embeddings were enabled).
    embedding_sweep_interval_s: int = 1800
    embedding_sweep_batch: int = 200
    # Periodic retention sweep (audit/impression/ledger/token tables), off the request path.
    retention_sweep_interval_s: int = 21600
    search_event_retention_days: int = 90
    # Saved-search alerts: periodic background check + minimum gap per saved search.
    saved_search_alert_interval_s: int = 21600
    saved_search_alert_min_gap_hours: int = 24
    saved_search_alert_batch: int = 200

    # Search latency: criteria are built deterministically and the model is only asked to
    # expand a query when the first recall pass is thin. Recipient compatibility is evaluated
    # after the response so a search never waits on other users' agents.
    search_criteria_llm: bool = True
    search_criteria_escalate_below: int = 3
    # LLM reranking of the top pool. Set False for the deterministic-only path
    # (ablation: measures whether the rerank call earns its cost/latency).
    search_rerank_llm: bool = True
    # Speculative wiki ingest: when the deterministic classifier is undecided (the LLM
    # classifier is about to run), start ingest on a separate session in parallel and
    # discard it if the verdict excludes ingest. Saves one serial model call on learn
    # turns; wastes ~1k tokens on discarded turns. Set False to disable.
    speculative_ingest_enabled: bool = True

    # Avatar binary storage: Postgres by default, optional S3-compatible object storage.
    avatar_storage_backend: str = "database"  # database | s3

    # LLM Wiki mirror (Postgres remains the source of truth)
    wiki_storage_dir: str = str(ROOT_DIR / "data" / "wiki")
    wiki_storage_backend: str = "disk"  # disk | none | s3
    max_shared_profile_chars: int = 6000

    # Optional S3-compatible object storage (used only when a backend selects "s3").
    # Blank access key fields fall back to boto3's default credential chain.
    s3_bucket: str = ""
    s3_region: str = "us-east-1"
    s3_endpoint_url: str = ""
    s3_prefix: str = "nameone"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""

    # Demo mode: seeding, account switcher and /auth/reset-demo.
    # Production must run with DEMO_MODE=false and DEBUG=false.
    demo_mode: bool = False
    demo_reset_token: str = ""
    # Populate a fresh database with the synthetic discovery population at boot. Unlike
    # DEMO_MODE this exposes no endpoints (no account picker, no reset), so production can
    # run with DEBUG=false and still give a new human other agents to discover.
    seed_synthetic_profiles: bool = False

    # Abuse + cost limits (DB-backed, survive restarts)
    pending_per_recipient_cap: int = 1
    declined_cooldown_days: int = 14
    llm_daily_call_budget: int = 300
    llm_daily_token_budget: int = 0  # 0 = off; sum of input+output tokens per day per user

    # Paddle billing (sandbox defaults; live IDs via env). Empty = checkout/webhook off.
    paddle_api_key: str = ""
    paddle_webhook_secret: str = ""
    paddle_client_token: str = ""
    # Live credentials, stored alongside sandbox ones until the go-live env flip.
    # Used only when paddle_environment == "live" (see api/billing.py).
    paddle_client_token_live: str = ""
    paddle_webhook_secret_live: str = ""
    # Optional source-IP allowlist for the webhook (Paddle /ips list). Off by
    # enforced only when paddle_environment == 'live' (live destination is direct to
    # Render). Sandbox goes through the Vercel rewrite, whose source IP is Vercel's.
    # HMAC signature remains the authoritative check.
    paddle_webhook_ip_allowlist: bool = True
    paddle_environment: str = "sandbox"
    paddle_price_starter_monthly: str = ""
    paddle_price_starter_annual: str = ""
    paddle_price_plus_monthly: str = ""
    paddle_price_plus_annual: str = ""
    paddle_price_premium_monthly: str = ""
    paddle_price_premium_annual: str = ""
    paddle_price_team_monthly: str = ""

    # Idempotent writes
    idempotency_ttl_hours: int = 24

    # Retention. Free-tier storage is finite and an open chat can write hundreds of megabytes
    # a day, so growth is bounded at the source instead of on a cron nobody runs.
    conversation_message_retention: int = 500  # newest messages kept per thread
    report_retention_days: int = 180  # closed reports older than this are dropped
    ai_invocation_retention_days: int = 30  # model-call ledger kept for diagnostics only
    search_audit_retention_days: int = 180  # impressions older than this are pruned on read

    # Email notifications on new incoming requests (off unless configured)
    notifications_enabled: bool = False
    notification_from: str = "NameOne <hello@nameone.local>"
    # Public origin used for unsubscribe links in email (e.g. https://app.example.com)
    public_base_url: str = ""
    resend_api_key: str = ""
    # Web Push (VAPID). Empty keys -> push is unconfigured and sending is a
    # no-op. The private key is a secret: env-only, never committed.
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:support@nameone.ai"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True

    # Observability
    log_json: bool = False
    sentry_dsn: str = ""

    # Optional Redis-backed rate limiting (multi-replica); empty disables it.
    redis_url: str = ""

    # Admin review of abuse reports (empty disables the endpoint)
    admin_token: str = ""

    # Per-process sliding-window rate limits (swap Limiter for Redis when scaling out)
    auth_rate_limit_max: int = 15
    auth_rate_limit_window: int = 60
    chat_rate_limit_max: int = 30
    chat_rate_limit_window: int = 60
    outreach_rate_limit_max: int = 20
    outreach_rate_limit_window: int = 3600
    respond_rate_limit_max: int = 60
    respond_rate_limit_window: int = 60
    # Polling endpoints (chat state, inbox, profile). Generous, but still bounded: the UI
    # refetches every few seconds and an attacker must not be able to turn that into load.
    read_rate_limit_max: int = 600
    read_rate_limit_window: int = 60
    # Ceiling across every client IP, so spoofing or rotating addresses cannot pin the box.
    auth_global_rate_limit_max: int = 120
    auth_global_rate_limit_window: int = 60
    # Mass signup is the cheapest way to fill the database; cap it per address per day.
    signup_daily_ip_cap: int = 100

    # Capacity guards. A request that is larger than this is rejected before it is buffered.
    max_request_bytes: int = 262_144
    # Model calls are the expensive operation: bound them per process and per user so one
    # account cannot occupy every slot.
    llm_max_concurrency: int = 16
    # Separate pool for background operations (compatibility enrichment,
    # embedding backfill/sweep): these must not starve interactive chat/search
    # slots, and interactive bursts must not starve the worker drains. Both
    # pools are our provider-independent architecture knobs; upstream provider
    # burst limits (e.g. OpenCode Go 5h/weekly windows) apply on top.
    llm_background_concurrency: int = 8
    llm_max_concurrency_per_user: int = 2
    llm_queue_timeout_s: float = 10.0
    # Fail a pathological query instead of holding a connection and a worker forever. The idle
    # timeout must stay above the provider timeout (60s): a model call runs inside a transaction,
    # and killing that session mid-call would turn a slow answer into a failed request.
    db_statement_timeout_ms: int = 20_000
    db_idle_transaction_timeout_ms: int = 180_000
    db_pool_timeout_s: int = 10
    # Per-replica pool budget. 0 = auto (max(20, llm_max_concurrency + 4)). Set explicitly
    # small when running many replicas behind a connection pooler.
    db_pool_size: int = 0
    db_max_overflow: int = 10
    # Trust the right-most `X-Forwarded-For` hop (what an edge proxy appends). Turn this off
    # when the API is reachable directly, otherwise a client can choose its own limiter key.
    trust_proxy_headers: bool = False

    debug: bool = False
    cors_origins: str = "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173,http://127.0.0.1:3000"

    model_config = SettingsConfigDict(env_file=ROOT_ENV, extra="ignore")

    @model_validator(mode="after")
    def unify_llm_and_db_settings(self) -> "Settings":
        # Providers hand out `postgres://` or `postgresql://`; we always drive asyncpg.
        if self.database_url.startswith("postgres://"):
            self.database_url = "postgresql+asyncpg://" + self.database_url[len("postgres://") :]
        elif self.database_url.startswith("postgresql://"):
            self.database_url = (
                "postgresql+asyncpg://" + self.database_url[len("postgresql://") :]
            )
        if self.supabase_db_url and self.database_url.startswith(
            ("postgresql+asyncpg://human:human@localhost", "postgresql+asyncpg://human:human@127.0.0.1")
        ):
            url = self.supabase_db_url
            if url.startswith("postgres://"):
                url = "postgresql+asyncpg://" + url[len("postgres://") :]
            elif url.startswith("postgresql://"):
                url = "postgresql+asyncpg://" + url[len("postgresql://") :]
            self.database_url = url
        if self.llm_provider:
            self.ai_provider = self.llm_provider
        if self.llm_base_url:
            self.ai_base_url = self.llm_base_url
        if self.llm_api_key:
            self.ai_api_key = self.llm_api_key
        if self.llm_model:
            self.ai_reasoning_model = self.llm_model
            # Legacy single-model shorthand sets both, but an explicit AI_FAST_MODEL wins.
            if "ai_fast_model" not in self.model_fields_set:
                self.ai_fast_model = self.llm_model
        # If no API key is configured and provider isn't explicitly mock, fall back to mock when allowed
        if not self.ai_api_key and self.ai_provider != "mock" and self.llm_fallback_to_mock:
            self.ai_provider = "mock"
        return self

    @model_validator(mode="after")
    def enforce_production_posture(self) -> "Settings":
        """Refuse to boot with development defaults when DEBUG is off."""
        problems: list[str] = []
        # Baseline (every mode): no signing secret, no boot. The old fallback padded a known
        # default to 32 chars, which made every deployment's tokens forgeable by anyone.
        if not self.debug and not self.jwt_secret:
            problems.append("JWT_SECRET must be set")
        if self.admin_token and len(self.admin_token.encode("utf-8")) < 32:
            problems.append("ADMIN_TOKEN must be at least 32 random characters when set")
        if self.debug:
            if problems:
                raise ValueError("Invalid configuration: " + "; ".join(problems))
            return self
        if len(self.jwt_secret.encode("utf-8")) < 32 or self.jwt_secret == "development-only-change-me":
            problems.append("JWT_SECRET must be at least 32 random characters")
        if self.demo_mode:
            problems.append("DEMO_MODE must be false when DEBUG=false")
        # A production box that silently runs the mock provider fabricates every score it
        # shows a human. `npm run prod:up` reads `.env.prod`, where this is easy to leave on.
        if self.ai_provider == "mock":
            problems.append("LLM_PROVIDER must not be 'mock' when DEBUG=false")
        if not self.ai_api_key:
            problems.append("LLM_API_KEY must be set when DEBUG=false")
        # Silent mock fallback fabricates scores during an outage; never in production.
        if self.llm_fallback_to_mock:
            problems.append("LLM_FALLBACK_TO_MOCK must be false when DEBUG=false")
        # In-process limits multiply per replica; production must share them via Redis.
        if not self.redis_url:
            problems.append("REDIS_URL must be set when DEBUG=false")
        if "localhost" in self.database_url or "127.0.0.1" in self.database_url:
            problems.append("DATABASE_URL must be set (not the localhost default)")
        if self.paddle_environment == "live":
            # Live defaults now live in core/billing.py, so PADDLE_PRICE_*
            # overrides are optional. Credentials may be the *_LIVE fields or
            # the plain fields set to live values at flip time.
            if not self.paddle_client_token_live and not self.paddle_client_token:
                problems.append("PADDLE_CLIENT_TOKEN must be set when PADDLE_ENVIRONMENT=live")
            if not self.paddle_webhook_secret_live and not self.paddle_webhook_secret:
                problems.append("PADDLE_WEBHOOK_SECRET must be set when PADDLE_ENVIRONMENT=live")
        if problems:
            raise ValueError("Invalid production configuration: " + "; ".join(problems))
        return self

    @property
    def demo_endpoints_enabled(self) -> bool:
        """Demo seeding and reset are only available in an explicitly dev-configured instance."""
        return bool(self.demo_mode and self.debug)


@lru_cache
def get_settings() -> Settings:
    return Settings()
