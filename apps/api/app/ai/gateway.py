import asyncio
import time
import weakref
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.http import shared_client
from app.ai.mock_provider import MockLLMProvider
from app.ai.openai_compatible import OpenAICompatibleProvider
from app.ai.opencode_go import OpenCodeGoProvider
from app.ai.provider import AIProvider, AIProviderError, AIResponse, ChatMessage, T
from app.core.abuse import record_ai_usage
from app.core.config import Settings, get_settings
from app.core.errors import AIConfigurationError, AppError
from app.models.entities import AIInvocation


# A model call is the most expensive thing this API does, and it can take tens of seconds.
# Two bounded pools keep a burst (or one abusive account) from opening an unbounded number of
# provider connections: a process-wide ceiling and a stricter per-user one. Keys are held per
# event loop because a semaphore must not be shared between loops (tests create one per session).
_global_slots: "weakref.WeakKeyDictionary[object, dict[int, asyncio.Semaphore]]" = (
    weakref.WeakKeyDictionary()
)
_MAX_USER_SLOTS = 4096


@dataclass
class _UserSlot:
    sem: asyncio.Semaphore
    depth: int = 0


_user_slots: "weakref.WeakKeyDictionary[object, dict[object, _UserSlot]]" = (
    weakref.WeakKeyDictionary()
)


def _semaphore(store, loop, key, limit: int) -> asyncio.Semaphore:
    entries = store.setdefault(loop, {})
    semaphore = entries.get(key)
    if semaphore is None:
        semaphore = asyncio.Semaphore(max(1, limit))
        entries[key] = semaphore
    return semaphore


def _user_slot(loop, user_id, limit: int) -> _UserSlot:
    entries = _user_slots.setdefault(loop, {})
    slot = entries.get(user_id)
    if slot is None:
        if len(entries) >= _MAX_USER_SLOTS:
            for stale_key, candidate in list(entries.items()):
                if candidate.depth == 0:
                    entries.pop(stale_key, None)
                    break
        slot = _UserSlot(asyncio.Semaphore(max(1, limit)))
        entries[user_id] = slot
    return slot


async def _acquire(semaphore: asyncio.Semaphore, timeout: float) -> None:
    try:
        await asyncio.wait_for(semaphore.acquire(), timeout=timeout)
    except TimeoutError:
        raise AppError(
            503,
            "ai_busy",
            "The agent is at capacity right now. Please retry in a moment.",
        ) from None


@asynccontextmanager
async def model_slot(user_id: UUID | None, *, background: bool = False):
    """Waits for capacity or fails fast with 503 instead of queueing without a bound."""
    settings = get_settings()
    loop = asyncio.get_running_loop()
    global_sem = _semaphore(
        _global_slots,
        loop,
        1 if background else 0,
        settings.llm_background_concurrency if background else settings.llm_max_concurrency,
    )
    user_slot = (
        _user_slot(loop, user_id, settings.llm_max_concurrency_per_user)
        if user_id is not None
        else None
    )
    acquired: list[asyncio.Semaphore] = []
    try:
        # Only acquisition failures mean "busy"; an error raised by the call itself must
        # surface as itself, not as a capacity problem.
        await _acquire(global_sem, settings.llm_queue_timeout_s)
        acquired.append(global_sem)
        if user_slot is not None:
            await _acquire(user_slot.sem, settings.llm_queue_timeout_s)
            acquired.append(user_slot.sem)
            user_slot.depth += 1
        yield
    finally:
        for semaphore in reversed(acquired):
            semaphore.release()
        if user_slot is not None and user_slot.sem in acquired:
            user_slot.depth = max(0, user_slot.depth - 1)


# Operations that run detached from a user's live turn (recipient compatibility
# enrichment, embedding backfill/sweeps). They draw from the separate background
# concurrency pool so a backlog of enrichment can never starve interactive
# chat/search slots (and vice versa). Provider-independent: the pool split is
# about our own latency classes, not any upstream provider's limits.
BACKGROUND_OPERATIONS = frozenset(
    {"evaluate_compatibility", "embedding_backfill", "embedding_sweep"}
)


_last_invocation_prune = 0.0


async def _prune_invocations(db: AsyncSession, days: int) -> None:
    """The ledger is diagnostics, not history: drop old rows on a timer, not on every call."""
    global _last_invocation_prune
    now = time.time()
    if now - _last_invocation_prune < 3600:
        return
    _last_invocation_prune = now
    await db.execute(
        delete(AIInvocation).where(
            AIInvocation.created_at < datetime.now(timezone.utc) - timedelta(days=days)
        )
    )


@dataclass(frozen=True)
class AIOperationContext:
    user_id: UUID | None
    request_id: str | None
    operation: str


class AIGateway:
    """Configurable LLM gateway supporting OpenCode Go, OpenAI-compatible providers, and Mock LLM."""

    def __init__(
        self,
        db: AsyncSession,
        context: AIOperationContext,
        settings: Settings | None = None,
        provider: AIProvider | None = None,
    ):
        self.db = db
        self.context = context
        self.settings = settings or get_settings()
        self.fallback_provider = MockLLMProvider()
        if provider:
            self.provider = provider
        elif self.settings.ai_provider == "mock":
            self.provider = MockLLMProvider()
        else:
            if not self.settings.ai_api_key:
                if self.settings.llm_fallback_to_mock:
                    self.provider = MockLLMProvider()
                else:
                    raise AIConfigurationError()
            else:
                providers = {
                    "openai_compatible": OpenAICompatibleProvider,
                    "opencode_go": OpenCodeGoProvider,
                    "mock": MockLLMProvider,
                }
                provider_type = providers.get(self.settings.ai_provider)
                if not provider_type:
                    raise AppError(503, "ai_provider_unsupported", "Configured AI provider is unsupported.")
                if provider_type is OpenCodeGoProvider:
                    self.provider = provider_type(
                        self.settings,
                        session_id=self.context.request_id,
                        client=shared_client(self.settings),
                    )
                elif provider_type is MockLLMProvider:
                    self.provider = MockLLMProvider()
                else:
                    self.provider = provider_type(
                        self.settings, client=shared_client(self.settings)
                    )

    async def _record(
        self,
        *,
        provider_name: str,
        model: str,
        started: float,
        success: bool,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        error_code: str | None = None,
        metadata: dict | None = None,
    ) -> None:
        # Update quota counters in this short transaction, then persist the ledger row.
        await record_ai_usage(
            self.db, self.context.user_id, input_tokens, output_tokens
        )
        self.db.add(
            AIInvocation(
                user_id=self.context.user_id,
                request_id=self.context.request_id,
                provider=provider_name,
                model=model,
                operation=self.context.operation,
                latency_ms=round((time.perf_counter() - started) * 1000),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                success=success,
                error_code=error_code,
                metadata_=metadata or {},
            )
        )
        await self.db.flush()
        # Close the transaction immediately so no connection/lock is held between LLM calls;
        # retention is handled by the periodic worker job.
        await self.db.commit()

    async def chat(self, messages: list[ChatMessage], *, model: str | None = None) -> AIResponse:
        selected = model or self.settings.ai_fast_model
        started = time.perf_counter()
        # Release any open DB transaction before waiting on / running the model call.
        await self.db.commit()
        try:
            async with model_slot(
                self.context.user_id,
                background=self.context.operation in BACKGROUND_OPERATIONS,
            ):
                response = await self.provider.chat(messages, model=selected)
            await self._record(
                provider_name=self.provider.name,
                model=response.model,
                started=started,
                success=True,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
            )
            return response
        except (AIProviderError, httpx.HTTPError, ValueError, KeyError) as exc:
            await self._record(
                provider_name=self.provider.name,
                model=selected,
                started=started,
                success=False,
                error_code=type(exc).__name__,
            )
            if self.settings.llm_fallback_to_mock and not isinstance(self.provider, MockLLMProvider):
                return await self.fallback_provider.chat(messages, model=selected)
            raise AppError(
                502,
                "ai_provider_unavailable",
                self._public_error(exc, "AI provider unavailable."),
            ) from exc

    async def chat_stream(self, messages: list[ChatMessage], *, model: str | None = None):
        """Yields reply fragments as the provider produces them; records one invocation."""
        selected = model or self.settings.ai_fast_model
        started = time.perf_counter()
        success = False
        error_code = None
        await self.db.commit()
        try:
            async with model_slot(
                self.context.user_id,
                background=self.context.operation in BACKGROUND_OPERATIONS,
            ):
                async for fragment in self.provider.chat_stream(messages, model=selected):
                    success = True
                    yield fragment
        except (AIProviderError, httpx.HTTPError, ValueError, KeyError) as exc:
            error_code = type(exc).__name__
            raise
        finally:
            try:
                await self._record(
                    provider_name=self.provider.name,
                    model=selected,
                    started=started,
                    success=success,
                    error_code=error_code,
                )
            except Exception:
                pass

    async def structured_output(
        self, messages: list[ChatMessage], schema: type[T], *, model: str | None = None
    ) -> T:
        selected = model or self.settings.ai_reasoning_model
        started = time.perf_counter()
        await self.db.commit()
        try:
            async with model_slot(
                self.context.user_id,
                background=self.context.operation in BACKGROUND_OPERATIONS,
            ):
                response = await self.provider.structured_output(messages, schema, model=selected)
            await self._record(
                provider_name=self.provider.name,
                model=response.model,
                started=started,
                success=True,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                metadata={"schema": schema.__name__, "protocol": response.protocol},
            )
            return response.data
        except (AIProviderError, httpx.HTTPError, ValueError, KeyError, RuntimeError) as exc:
            await self._record(
                provider_name=self.provider.name,
                model=selected,
                started=started,
                success=False,
                error_code=type(exc).__name__,
            )
            # No mock fallback for structured output, ever: a fabricated compatibility
            # score is worse than an honest 502 the caller can retry.
            raise AppError(
                502,
                "ai_provider_unavailable",
                self._public_error(exc, "AI provider unavailable or returned invalid structured output."),
            ) from exc

    async def embed(
        self,
        texts: list[str],
        *,
        model: str | None = None,
        allow_fallback: bool = True,
    ) -> list[list[float]]:
        """Returns one vector per input text. Raises on failure so callers can degrade.

        `allow_fallback=False` is used by the semantic index: a mock vector would be noise in
        a real embedding column, so a failure must mean "no embedding", not "fake embedding".
        """
        selected = model or self.settings.ai_embedding_model
        started = time.perf_counter()
        await self.db.commit()
        try:
            async with model_slot(
                self.context.user_id,
                background=self.context.operation in BACKGROUND_OPERATIONS,
            ):
                vectors = await self.provider.embed(texts)
            await self._record(
                provider_name=self.provider.name,
                model=selected or "default",
                started=started,
                success=True,
                metadata={"count": len(texts), "dim": len(vectors[0]) if vectors else 0},
            )
            return vectors
        except (AIProviderError, httpx.HTTPError, ValueError, KeyError, RuntimeError) as exc:
            await self._record(
                provider_name=self.provider.name,
                model=selected or "default",
                started=started,
                success=False,
                error_code=type(exc).__name__,
            )
            if allow_fallback and self.settings.llm_fallback_to_mock and not isinstance(
                self.provider, MockLLMProvider
            ):
                return await self.fallback_provider.embed(texts)
            raise AppError(
                502,
                "ai_embeddings_unavailable",
                self._public_error(exc, "AI embedding provider unavailable."),
            ) from exc

    @staticmethod
    def _public_error(exc: Exception, fallback: str) -> str:
        if isinstance(exc, AIProviderError):
            status = f" ({exc.status_code})" if exc.status_code else ""
            return f"{fallback} {exc.provider}/{exc.protocol}{status}: {exc.detail}"
        return f"{fallback} Check AI_API_KEY, AI_BASE_URL, and configured models."
