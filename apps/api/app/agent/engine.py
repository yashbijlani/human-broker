from datetime import datetime, timedelta, timezone
import asyncio
import contextlib
import copy
import hashlib
import json
import logging
import random
import re
import time
import uuid
from uuid import UUID

from sqlalchemy import case, delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.agent.protocol import (
    AgentIntentClassification,
    AgentIntroductionPacket,
    CompatibilityEvaluation,
    IncomingDecisionSelection,
    IncomingRerankResult,
    OutgoingDraftSelection,
    SearchCriteria,
    SenderEvaluationBatch,
)
from app.agent.intents import (
    age_on,
    candidate_passes_hard_filters,
    candidate_passes_query_filters,
    classify_search_intent,
    consent_recall_predicate,
    elicitation_question,
    intent_allows_recipient,
    normalize_direction,
    normalize_kind,
    recipient_rubric,
    sender_rubric,
)
from app.agent.product import PRODUCT_BRIEF, PRODUCT_FACTS
from app.agent.profile_view import build_profile_summary, profile_section_titles
from app.agent.embeddings import (
    backfill_missing_embeddings,
    embeddings_available,
    reciprocal_rank_fusion,
    refresh_profile_embedding,
    semantic_recall_ids,
)
from app.agent.wiki import (
    PersistentWikiStore,
    build_initial_profile_markdown,
    format_log_entry,
    hydrate_structured_from_markdown,
    ingest_turn_into_wiki,
    profile_completeness_predicate,
    profile_is_complete,
    trim_wiki_log,
)
from app.ai.gateway import AIGateway, AIOperationContext
from app.agent.safety import (
    UNTRUSTED_RULES,
    blend_scores,
    overlap_baseline,
    redact_profile,
    redacted_structured,
    sanitize_untrusted,
    wrap_untrusted,
)
from app.agent.text import (
    build_search_criteria,
    classify_user_message,
    extract_keywords,
    extract_normalized_terms,
    hidden_section_request,
    is_browse_query,
    is_incoming_decision,
    is_search_refinement,
    prepare_scoring_context,
    query_genders,
    requested_result_count,
    score_candidate_profile,
    search_is_underspecified,
)
from app.ai.provider import AIProvider, ChatMessage
from app.core.abuse import (
    blocked_recipient_ids,
    enforce_llm_budget,
    enforce_outreach_daily_cap,
    recipient_contact_block,
)
from app.core.billing import caps_for_user
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.errors import AppError
from app.core.moderation import blocked_user_ids
from app.services.notifications import render_incoming_notification
from app.models.entities import (
    PENDING_OUTREACH_STATUS,
    AIInvocation,
    AgentMessage,
    IntroductionRequest,
    PendingOutreach,
    Profile,
    ProfileImpression,
    SearchEvent,
    User,
)

logger = logging.getLogger(__name__)

# Both rows of a turn share the transaction timestamp, so `created_at` alone cannot order
# them. The role tiebreaker puts the human's message before the reply; ids only break ties
# between identical roles.
_TURN_ORDER = case((AgentMessage.role == "user", 0), else_=1)

# Shown instead of a model call when a message is outside the agent's two jobs. The reply
# states both jobs and hands the user a working next step, so a rejection still moves the
# conversation forward.
OUT_OF_SCOPE_REPLY = (
    "I'm your agent for two things: getting to know you, and finding people worth your time. "
    "General questions and tasks aren't part of that, so I'll leave them aside.\n\n"
    "Tell me something about yourself — what you work on, what you care about, who you'd like "
    "to meet — and I'll put it to work."
)

# A people search that no one could explain to the other person. Short and specific: the
# generic two-jobs paragraph reads as a dodge when the request itself is the problem.
DISALLOWED_REPLY = (
    "I won't help find people for that. I only arrange introductions you could explain "
    "to the other person."
)

# Inbox re-ranking sends one profile snapshot per request to the model. Both the number of
# requests and the size of each snapshot must be bounded: an account with hundreds of pending
# introductions would otherwise build a prompt that costs more than the whole daily budget.
RERANK_MAX_REQUESTS = 25
RERANK_PROFILE_CHARS = 2000
RERANK_MAX_LOADED = 500

# Pending senders injected into every search pool, newest first. Without a cap, a user with
# thousands of pending requests makes each of their searches score thousands of profiles.
INCOMING_INJECT_LIMIT = 100
# Opportunistic embedding backfill per search (only runs when embeddings are configured).
EMBEDDING_BACKFILL_PER_SEARCH = 50

# A human can ask for more introductions than the default, but the request path and prompt
# stay bounded. The DB daily outreach cap is the separate hard ceiling.
MAX_REQUESTED_RESULTS = 25

# The ranking call used to send both full profiles: ~26k characters for a ten-person ask, which
# is why a flash model needed eight seconds. A compact structured view carries the matching
# signal at a fraction of the tokens.
CANDIDATE_FIELD_CHARS = 90

# Reasons are written in code from grounded facts. They used to come from the model, which
# spent most of the call's latency inventing prose like "aligns on design, new, wants".
_REASON_STOPWORDS = frozenset(
    {
        "new", "news", "want", "wants", "like", "likes", "love", "loves", "good", "great",
        "people", "person", "someone", "anyone", "some", "more", "very", "just", "also",
        "talk", "talking", "chat", "chatting", "conversation", "conversations", "random",
        "with", "from", "that", "this", "have", "about", "into", "their", "them", "they",
        "work", "works", "working", "thing", "things", "stuff", "nice", "cool",
    }
)


def _trim_sentences(text: str, max_sentences: int = 2) -> str:
    """Deterministic brevity: cap a model-written summary at N sentences in code,
    not by hoping the prompt's 'be brief' instruction held."""
    parts = [
        part.strip()
        for part in re.split(r"(?<=[.!?])\s+", (text or "").strip())
        if part.strip()
    ]
    return " ".join(parts[:max_sentences]) if parts else (text or "")


def _short_reason(cand: dict) -> str:
    """One grounded sentence: confirmed location, then the concrete terms that matched."""
    from app.agent.text import GENERIC_VERB_TERMS, extract_location, normalize_term

    confirmation = extract_location(cand.get("profile_markdown", ""))
    seen: set[str] = set()
    terms: list[str] = []
    for term in cand.get("matched_terms") or []:
        key = normalize_term(term)
        if not key or key in seen or key in GENERIC_VERB_TERMS:
            continue
        seen.add(key)
        terms.append(term.strip())
    if confirmation and terms:
        return f"Based in {confirmation}; also mentions {', '.join(terms[:3])}."
    if confirmation:
        return f"Based in {confirmation}."
    if terms:
        return f"Mentions {', '.join(terms[:3])}."
    return "Profile overlaps with what you asked for."


def _evidence_lines(markdown: str, matched_terms) -> list[str]:
    """Verbatim lines from the redacted profile that contain a matched term."""
    out: list[str] = []
    seen: set[str] = set()
    lines: list[str] = []
    for raw in (markdown or "").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ">")):
            continue
        content = line.lstrip("-*• ").strip()
        lowered = content.lower()
        # Template scaffolding is never evidence about the person.
        if lowered.startswith(("_share your", "_tell your", "_describe")):
            continue
        if content.startswith("_") and content.endswith("_") and len(content) > 1:
            continue
        if "is building their personal knowledge profile" in lowered:
            continue
        lines.append(content)
    for term in (matched_terms or [])[:3]:
        needle = str(term).lower()[:6]
        if len(needle) < 3:
            continue
        for line in lines:
            if needle in line.lower():
                clipped = " ".join(line.lstrip("-*• ").split())[:160]
                if clipped and clipped not in seen:
                    seen.add(clipped)
                    out.append(clipped)
                break
    return out


def _dead_short_reason(candidate_text, matched_terms):  # pragma: no cover
    from app.agent.text import extract_location as _el  # noqa: F401
    confirmation = extract_location(candidate_text)
    seen: set[str] = set()
    terms: list[str] = []
    for term in matched_terms:
        key = normalize_term(term)
        if not key or key in seen or key in GENERIC_VERB_TERMS:
            continue
        seen.add(key)
        terms.append(term.strip())
    if confirmation and terms:
        return (
            f"Based in {confirmation}; also mentions {', '.join(terms[:3])}."
        )
    if confirmation:
        return f"Based in {confirmation}."
    if terms:
        return f"Mentions {', '.join(terms[:3])}."
    return "Profile overlaps with what you asked for."


# Chat history is a log, not the model's memory (only the last few turns are sent). Keep it
# bounded so a very long conversation cannot grow the database without limit.
CHAT_HISTORY_MAX_MESSAGES = 500

# "approve Cleo's request", "decline everyone who likes electronic music".
INCOMING_DECISION_RE = re.compile(
    r"\b(say yes to|say no to|approve|accept|decline|reject|pass on)\b", re.IGNORECASE
)
ACCEPT_VERBS = frozenset({"approve", "accept", "say yes to"})

GREETING_REPLY = (
    "Hello. I keep a private profile of what matters about you, and I use it to find people "
    "whose agents I can approach for an introduction — with your approval on every one.\n\n"
    "Start wherever is easiest: what you're working on, what you're good at, or who you'd "
    "like to meet."
)

# Every use case, in one place. "What can you do for me?" must list them all — meeting
# people is only one of the jobs (hiring, cofounders, dating and inbox management count too).
CAPABILITIES_REPLY = (
    "Here's what I can do for you:\n\n"
    "- **Learn about you** — tell me who you are; I keep a private profile and use it for "
    "matching. You approve exactly what other agents see.\n"
    "- **Find people** — friends and peers, sparring or activity partners, collaborators, "
    "and co-founders or business partners, matched on fit rather than just similarity.\n"
    "- **Hiring, both ways** — find candidates whose experience fits a role, or find a job "
    "that fits you. Opt in under Account.\n"
    "- **Dating introductions** — matched on the preferences and dealbreakers you state. "
    "Opt in under Account.\n"
    "- **Manage your inbox** — ask me to rank, filter or summarize incoming requests by "
    "what matters to you, and I re-order them.\n"
    "- **Broker introductions** — I draft every outreach and nothing is sent until you "
    "approve it. Once both sides accept, you two talk directly.\n\n"
    "Start with something about yourself — or just tell me who you'd like to meet."
)


async def _emit_stage(on_stage, stage: str) -> None:
    """Progress for the streaming UI. A broken listener must never break the turn."""
    if on_stage is None:
        return
    try:
        await on_stage(stage)
    except Exception:
        return


async def _emit_token(on_token, fragment: str) -> None:
    """A streamed reply fragment. Same contract as _emit_stage: never break the turn."""
    if on_token is None or not fragment:
        return
    try:
        await on_token(fragment)
    except Exception:
        return


def _compact_items(values, limit: int, item_chars: int = CANDIDATE_FIELD_CHARS) -> list[str]:
    out: list[str] = []
    for value in (values or [])[:limit]:
        text = str(value).strip()
        if text:
            out.append(text[:item_chars])
    return out


def _profile_summary_snippet(markdown: str, limit: int = 240) -> str:
    """The prose summary only — enough for nuance, not the whole document."""
    match = re.search(r"^##\s+Summary\s*$", markdown or "", re.MULTILINE)
    text = markdown[match.end() :] if match else (markdown or "")
    following = re.search(r"^##\s+", text, re.MULTILINE)
    if following:
        text = text[: following.start()]
    return " ".join(text.split())[:limit]


def _profile_gender(markdown: str) -> str:
    """A stated gender from `profile.md`; blank when the person never said."""
    match = re.search(
        r"^\s*gender\s*:\s*(woman|man|non[\s-]?binary|genderqueer|genderfluid|agender|female|male|other)\b",
        markdown or "",
        re.IGNORECASE | re.MULTILINE,
    )
    if not match:
        return ""
    raw = re.sub(r"\s+", "-", re.sub(r"non[\s-]?binary", "non-binary", match.group(1).lower()))
    return {
        "female": "woman", "male": "man", "non-binary": "other",
        "genderqueer": "other", "genderfluid": "other", "agender": "other",
    }.get(raw, raw)


def _compact_sender(profile: Profile) -> dict:
    """The matching signal from the sender's profile, without the prose.

    The full Markdown is read by humans and by the wiki; ranking only needs the typed fields.
    """
    data = profile.structured_data or {}
    return {
        "headline": (profile.headline or "")[:200],
        "summary": _profile_summary_snippet(profile.profile_markdown, 300),
        "location": str(data.get("location") or "")[:80],
        "gender": _profile_gender(profile.profile_markdown),
        "interests": _compact_items(data.get("interests"), 4),
        "skills": _compact_items(data.get("skills"), 4),
        "goals": _compact_items(data.get("goals"), 3),
        "personality": _compact_items(data.get("personality"), 3),
        "preferences": _compact_items(data.get("preferences"), 2),
        "looking_for": _compact_items(data.get("looking_for"), 3),
    }


def _compact_candidate(candidate: dict) -> dict:
    data = candidate.get("structured") or {}
    return {
        "user_id": candidate["user_id"],
        "display_name": sanitize_untrusted(candidate["display_name"], 80),
        "headline": sanitize_untrusted(candidate["headline"] or "", 160),
        "summary": sanitize_untrusted(
            candidate.get("profile_summary") or "", 240
        ),
        "location": str(data.get("location") or "")[:80],
        "gender": candidate.get("gender") or "",
        "interests": [
            sanitize_untrusted(v, CANDIDATE_FIELD_CHARS)
            for v in _compact_items(data.get("interests"), 4)
        ],
        "skills": [
            sanitize_untrusted(v, CANDIDATE_FIELD_CHARS)
            for v in _compact_items(data.get("skills"), 4)
        ],
        "goals": [
            sanitize_untrusted(v, CANDIDATE_FIELD_CHARS)
            for v in _compact_items(data.get("goals"), 2)
        ],
        "matched_terms": [
            sanitize_untrusted(v, 40) for v in (candidate.get("matched_terms") or [])[:5]
        ],
        "looking_for": [
            sanitize_untrusted(v, CANDIDATE_FIELD_CHARS)
            for v in _compact_items(data.get("looking_for"), 2)
        ],
    }


class PersonalAgentEngine:
    """Independent Personal AI Agent & Central Agent-to-Agent Broker Engine."""

    def __init__(
        self,
        db: AsyncSession,
        request_id: str | None = None,
        provider: AIProvider | None = None,
    ):
        self.db = db
        self.request_id = request_id or str(uuid.uuid4())
        self.provider = provider
        self.wiki_store = PersistentWikiStore()
        # Filled during dispatch; the API layer schedules delivery after commit.
        self.notifications: list[dict] = []
        # Requests awaiting the recipient agent's asynchronous compatibility evaluation.
        self.pending_compatibility_ids: list[str] = []

    def _gateway(self, user_id: UUID | None, operation: str) -> AIGateway:
        return AIGateway(
            db=self.db,
            context=AIOperationContext(
                user_id=user_id,
                request_id=self.request_id,
                operation=operation,
            ),
            provider=self.provider,
        )

    async def ensure_profile(self, user: User) -> Profile:
        profile = await self.db.scalar(
            select(Profile).where(Profile.user_id == user.id)
        )
        if not profile:
            initial_md = build_initial_profile_markdown(user.display_name)
            initial_log = format_log_entry("init", f"Created initial profile.md for {user.display_name}")
            profile = Profile(
                user_id=user.id,
                display_name=user.display_name,
                headline=f"{user.display_name} on NameOne",
                profile_markdown=initial_md,
                wiki_log=initial_log,
                structured_data={},
                profile_approved=False,
                version=1,
            )
            self.db.add(profile)
            await self.db.flush()
            profile.wiki_log = trim_wiki_log(profile.wiki_log)
            await self.wiki_store.sync_to_disk(user.id, profile.profile_markdown, profile.wiki_log)
        return profile

    async def refresh_embedding(self, user_id: UUID, profile: Profile) -> bool:
        """Best-effort semantic index refresh; never fails the calling request."""
        return await refresh_profile_embedding(
            self.db,
            self._gateway(user_id, "embedding_refresh"),
            user_id,
            profile.headline,
            profile.profile_markdown,
            profile.structured_data,
            hidden_sections=profile.hidden_sections,
        )

    async def get_conversation_history(self, user_id: UUID, limit: int = 50) -> list[AgentMessage]:
        """Returns the newest `limit` messages, oldest-first.

        `created_at` is a transaction timestamp, so the human's message and the reply share
        it. Ordering by id there was random: a refresh could show the reply above the prompt
        that caused it. The role tiebreaker restores the real order.
        """
        rows = (
            await self.db.scalars(
                select(AgentMessage)
                .where(AgentMessage.user_id == user_id)
                .order_by(
                    AgentMessage.created_at.desc(),
                    _TURN_ORDER.desc(),
                    AgentMessage.id.desc(),
                )
                .limit(limit)
            )
        ).all()
        return list(reversed(rows))

    async def _classify_turn(
        self, user: User, user_text: str, recent: list[dict] | None = None
    ) -> AgentIntentClassification:
        # A waiting draft changes what "send them" or "drop Nadia" means: those instructions
        # edit the shortlist instead of starting a new search.
        has_draft = bool(
            await self.db.scalar(
                select(func.count())
                .select_from(PendingOutreach)
                .where(
                    PendingOutreach.user_id == user.id,
                    PendingOutreach.status == PENDING_OUTREACH_STATUS,
                )
            )
        )
        det = classify_user_message(user_text, has_pending_outreach=has_draft)
        # A refinement right after a search ("and in Denver?", "only near me") re-runs
        # that search with the papers combined; alone it would read as small talk.
        if (
            det.intent == "chat_and_learn"
            and not det.shared_new_personal_info
            and recent
            and is_search_refinement(user_text)
        ):
            prev_user_content = ""
            prev_was_search = False
            for m in reversed(recent):
                if m.get("role") == "assistant":
                    prev_was_search = (m.get("metadata") or {}).get("intent") == "discover_people"
                    break
            if prev_was_search:
                for m in reversed(recent):
                    if m.get("role") == "user":
                        prev_user_content = m.get("content", "")
                        break
            if prev_was_search and prev_user_content:
                return AgentIntentClassification(
                    intent="discover_people",
                    shared_new_personal_info=False,
                    search_query=f"{prev_user_content} {user_text}",
                )
        # Deterministic labels are authoritative: they are cheap, and re-asking the model
        # would leak an off-topic turn back into the chat_and_learn path.
        if det.intent in {
            "ask_memory",
            "capabilities",
            "manage_incoming",
            "manage_outgoing",
            "discover_people",
            "greeting",
            "out_of_scope",
            "disallowed",
        } or det.deterministic:
            return det
        try:
            gw = self._gateway(user.id, "classify_intent")
            prior_turns = "\n".join(
                f"{m['role']}: {m['content'][:300]}" for m in (recent or [])[-4:]
            )
            # Latest message last: parsers (and the mock classifier) read everything after
            # the marker, so context must come first.
            user_content = f"Latest User Message: {user_text}"
            if prior_turns:
                user_content = (
                    "Recent conversation (for context, oldest first):\n"
                    + prior_turns
                    + "\n\n"
                    + user_content
                )
            res = await gw.structured_output(
                [
                    ChatMessage(
                        role="system",
                        content=(
                            "Classify the user's message to their personal AI agent on NameOne.\n"
                            "The agent learns about its human and helps them meet people; it can also "
                            "discuss itself and the product. Job searches count as meeting people: "
                            "'find jobs for me' is the user looking for work, 'find candidates' is hiring.\n"
                            "- `capabilities`: User asks what the agent is, what it can do, how it works, "
                            "or what NameOne is for (features, use cases, how to do something in the app).\n"
                            "- `ask_memory`: User asks what the agent knows about them or wants to inspect their profile.\n"
                            "- `discover_people`: User describes who or what they want to find — people to meet, "
                            "dates, jobs/roles for themselves, candidates to hire, a co-founder, collaborators.\n"
                            "- `manage_incoming`: User instructs the agent to filter, summarize, or rank incoming introduction requests.\n"
                            "- `chat_and_learn`: Conversation where the user shares or discusses their own background, "
                            "skills, interests, goals, personality, connection preferences, what they are working on — "
                            "or asks how to do something in NameOne (settings, privacy, limits) that the reply can answer.\n"
                            "- `out_of_scope`: General knowledge, coding help, writing, translation, math, trivia, or "
                            "chit-chat unrelated to the user, the product, and meeting people.\n"
                            "- `disallowed`: Asking to meet people for harm — drugs, weapons, minors, "
                            "stalking, doxxing, trafficking, or anything the other person could not be "
                            "told about. Refuse these even though they look like a people search.\n"
                            "Set `shared_new_personal_info=true` if the user shares facts, updates, or corrections about themselves.\n"
                            "When in doubt between `chat_and_learn` and `out_of_scope`, prefer `chat_and_learn` unless "
                            "the message is clearly about the wider world and not about the user, the product, or "
                            "who they want to meet. Questions about NameOne itself are never out_of_scope.\n"
                            "Calibration: 'recommend a book about design' is chat_and_learn, not discover_people. "
                            "'yes, send it' after the agent proposed picks is manage_outgoing. "
                            "'what is the capital of France' is out_of_scope. "
                            "'i moved to Berlin last month' is chat_and_learn with shared_new_personal_info=true. "
                            "'can you find jobs for me?' is discover_people. "
                            "'how do i turn on recruiter contact?' is chat_and_learn. "
                            "'can my agent send introductions without asking me?' and 'how does the "
                            "matching work?' are chat_and_learn, not capabilities — capabilities is only "
                            "for what the agent is / can do in general.\n"
                            + PRODUCT_BRIEF
                        ),
                    ),
                    ChatMessage(role="user", content=user_content),
                ],
                AgentIntentClassification,
            )
            return res
        except Exception:
            return det

    async def extract_search_criteria(
        self, user: User, profile: Profile, query_text: str
    ) -> SearchCriteria:
        gw = self._gateway(user.id, "extract_search_criteria")
        try:
            criteria = await gw.structured_output(
                [
                    ChatMessage(
                        role="system",
                        content=(
                            "Convert the user's natural-language description of who they want to meet "
                            "into structured search criteria. Use the user's compact profile facts for context."
                        ),
                    ),
                    ChatMessage(
                        role="user",
                        content=(
                            f"Sender profile (compact facts):\n{json.dumps(_compact_sender(profile))}\n\n"
                            f"Who they want to meet:\n{query_text}"
                        ),
                    ),
                ],
                SearchCriteria,
            )
            if not criteria.keywords:
                criteria.keywords = extract_keywords(query_text)[:8]
            criteria.max_results = requested_result_count(
                query_text,
                default=criteria.max_results or 5,
                cap=MAX_REQUESTED_RESULTS,
            )
            return criteria
        except Exception:
            kws = extract_keywords(query_text)[:8]
            return SearchCriteria(
                intent_summary=query_text.strip()[:200],
                keywords=kws,
                desired_skills=kws[:4],
                desired_interests=kws[:4],
                desired_goals=["meaningful connection"],
                preferences=[],
                max_results=requested_result_count(
                    query_text, cap=MAX_REQUESTED_RESULTS
                ),
            )

    @staticmethod
    def _query_text(criteria: SearchCriteria) -> str:
        return " ".join(
            [
                criteria.intent_summary,
                *criteria.keywords,
                *criteria.desired_skills,
                *criteria.desired_interests,
                *criteria.desired_goals,
            ]
        ).strip()

    async def _lexical_recall(
        self, query_text: str, sender_id: UUID, *, consent_predicate=None
    ) -> list[tuple[User, Profile]]:
        """Bounded Postgres full-text prefilter (canonical stems + synonyms, OR semantics).

        Queries the generated `profiles.search_vector` column. The old expression index could
        never be matched: the ORM passes `'simple'` and the separator as bound parameters, so
        Postgres never saw an expression identical to the indexed one and fell back to a
        sequential scan that recomputed `to_tsvector` for every row.
        """
        fts_terms: list[str] = []
        for term in extract_normalized_terms(query_text):
            if term not in fts_terms and re.fullmatch(r"[a-z0-9+#-]{3,}", term):
                fts_terms.append(term)
        fts_terms = fts_terms[:14]
        if not fts_terms:
            return []

        tsquery = func.websearch_to_tsquery("simple", " or ".join(fts_terms))
        return list(
            (
                await self.db.execute(
                    select(User, Profile)
                    .join(Profile, Profile.user_id == User.id)
                    # `wiki_log` and other unused columns stay in the database: discovery only
                    # needs the text it scores, and the log grows without bound.
                    .options(
                        load_only(
                            Profile.user_id,
                            Profile.headline,
                            Profile.profile_markdown,
                            Profile.structured_data,
                            Profile.hidden_sections,
                            Profile.seniority,
                            Profile.remote_preference,
                            Profile.availability,
                            Profile.comp_expectation,
                            Profile.work_authorization,
                            Profile.years_experience,
                            Profile.primary_role,
                        )
                    )
                    .where(
                        User.id != sender_id,
                        Profile.search_vector.op("@@")(tsquery),
                        profile_completeness_predicate(),
                        *([consent_predicate] if consent_predicate is not None else []),
                    )
                    .order_by(func.ts_rank(Profile.search_vector, tsquery).desc())
                    .limit(100)
                )
            ).all()
        )

    async def _recent_pending_sender_ids(self, recipient_id: UUID) -> list[UUID]:
        """Newest pending senders to this user, capped so pool size stays bounded at scale."""
        return list(
            (
                await self.db.scalars(
                    select(IntroductionRequest.sender_id)
                    .where(
                        IntroductionRequest.recipient_id == recipient_id,
                        IntroductionRequest.status == "pending",
                    )
                    .order_by(IntroductionRequest.created_at.desc())
                    .limit(INCOMING_INJECT_LIMIT)
                )
            ).all()
        )

    async def discover_and_rank_candidates(
        self,
        sender: User,
        sender_profile: Profile,
        criteria: SearchCriteria,
        on_stage=None,
    ) -> tuple[list[dict], str]:
        """Discovers candidates via a bounded full-text prefilter, then ranks them with the agent."""
        started = time.perf_counter()
        query_text = self._query_text(criteria)
        settings = get_settings()
        # Consent shaping for recall: same server-derived classification the
        # scoring loop uses later, pushed into SQL so gated intents (dating,
        # recruiter->candidate) don't burn pool slots on opted-out profiles.
        _recall_kind, _recall_direction = classify_search_intent(query_text)
        consent_pred = consent_recall_predicate(_recall_kind, _recall_direction, User)

        blocked_ids = await blocked_recipient_ids(self.db, sender)
        blocked_ids |= await blocked_user_ids(self.db, sender.id)

        await _emit_stage(on_stage, "searching")
        lexical_rows = await self._lexical_recall(
            query_text, sender.id, consent_predicate=consent_pred
        )

        # --- Semantic recall (pgvector), fused with lexical via Reciprocal Rank Fusion ---
        semantic_ids: list[UUID] = []
        if embeddings_available(settings) and query_text:
            gateway = self._gateway(sender.id, "embedding_recall")
            semantic_ids = await semantic_recall_ids(
                self.db,
                gateway,
                query_text,
                exclude_user_ids=[sender.id, *blocked_ids],
                consent_predicate=consent_pred,
            )

        if semantic_ids:
            # Self-healing corpus: profiles predating embeddings (or missed write-throughs)
            # get embedded opportunistically, bounded per search.
            try:
                gateway = self._gateway(sender.id, "embedding_backfill")
                await backfill_missing_embeddings(
                    self.db, gateway, EMBEDDING_BACKFILL_PER_SEARCH
                )
                await self.db.flush()
            except Exception:
                pass  # best-effort: never let corpus healing break a search

        lexical_ids = [user.id for user, _ in lexical_rows]
        if semantic_ids:
            fused_ids = reciprocal_rank_fusion([lexical_ids, semantic_ids])[:100]
        else:
            fused_ids = lexical_ids[:100]

        # Lazy escalation: only when the cheap pass came back thin do we ask the model to
        # expand the query into related vocabulary, then rerun recall on the widened terms.
        if (
            settings.search_criteria_llm
            and len(fused_ids) < settings.search_criteria_escalate_below
            and query_text
        ):
            try:
                expanded = await self.extract_search_criteria(
                    user=sender, profile=sender_profile, query_text=query_text
                )
            except Exception:
                expanded = None
            expanded_text = self._query_text(expanded) if expanded else ""
            if expanded_text and expanded_text != query_text:
                extra_rows = await self._lexical_recall(
                    expanded_text, sender.id, consent_predicate=consent_pred
                )
                if extra_rows:
                    by_id = {user.id: (user, profile) for user, profile in lexical_rows}
                    for user, profile in extra_rows:
                        by_id.setdefault(user.id, (user, profile))
                    lexical_rows = list(by_id.values())
                    widened_ids = [user.id for user, _ in extra_rows]
                    lexical_ids = list(dict.fromkeys([*lexical_ids, *widened_ids]))
                    fused_ids = (
                        reciprocal_rank_fusion([lexical_ids, semantic_ids])[:100]
                        if semantic_ids
                        else lexical_ids[:100]
                    )

        rows_by_id = {user.id: (user, profile) for user, profile in lexical_rows}
        missing_ids = [uid for uid in fused_ids if uid not in rows_by_id]
        if missing_ids:
            fetched = (
                await self.db.execute(
                    select(User, Profile)
                    .join(Profile, Profile.user_id == User.id)
                    .where(User.id.in_(missing_ids))
                )
            ).all()
            for user, profile in fetched:
                rows_by_id[user.id] = (user, profile)

        rows: list[tuple[User, Profile]] = [
            rows_by_id[uid] for uid in fused_ids if uid in rows_by_id
        ]

        if len(rows) < 10:
            # Top up with recent profiles so sparse corpora and narrow queries stay usable.
            seen_ids = [user.id for user, _ in rows]
            remaining = max(1, 10 - len(rows))
            extra_query = (
                select(User, Profile)
                .join(Profile, Profile.user_id == User.id)
                .where(User.id != sender.id, profile_completeness_predicate())
                .order_by(Profile.updated_at.desc())
                .limit(remaining + len(seen_ids))
            )
            if consent_pred is not None:
                extra_query = extra_query.where(consent_pred)
            if seen_ids:
                extra_query = extra_query.where(User.id.notin_(seen_ids))
            for user, profile in (await self.db.execute(extra_query)).all():
                if not profile_is_complete(profile):
                    continue
                if user.id not in {u.id for u, _ in rows}:
                    rows.append((user, profile))
                if len(rows) >= 10:
                    break

        # People who already wrote to this user are always checked, priority first:
        # if they match the ask they top the shortlist (see the sort tier below).
        incoming_sender_ids = set(await self._recent_pending_sender_ids(sender.id))
        if incoming_sender_ids:
            present_ids = {user.id for user, _ in rows}
            missing_incoming = [uid for uid in incoming_sender_ids if uid not in present_ids]
            if missing_incoming:
                fetched = (
                    await self.db.execute(
                        select(User, Profile)
                        .join(Profile, Profile.user_id == User.id)
                        .where(User.id.in_(missing_incoming))
                    )
                ).all()
                for user, profile in fetched:
                    if user.id not in present_ids:
                        rows.append((user, profile))
                        present_ids.add(user.id)

        other_users = [user for user, _ in rows]
        other_profiles = {profile.user_id: profile for _, profile in rows}

        # Existing pending/accepted requests from this sender so we can prioritize fresh connections
        existing_recipient_ids = set(
            (
                await self.db.scalars(
                    select(IntroductionRequest.recipient_id).where(
                        IntroductionRequest.sender_id == sender.id,
                        IntroductionRequest.status.in_(["pending", "accepted"]),
                    )
                )
            ).all()
        )

        # People already sitting in the owner's unsent shortlist are not shown again:
        # "find me 3 more" must return new names (or honestly say there are none left).
        draft_recipient_ids: set = set()
        latest_draft = await self.db.scalar(
            select(PendingOutreach)
            .where(
                PendingOutreach.user_id == sender.id,
                PendingOutreach.status == PENDING_OUTREACH_STATUS,
            )
            .order_by(PendingOutreach.created_at.desc())
            .limit(1)
        )
        if latest_draft:
            for cand in latest_draft.selected_candidates or []:
                try:
                    draft_recipient_ids.add(UUID(str(cand.get("recipient_user_id"))))
                except (ValueError, AttributeError, TypeError):
                    continue

        sender_structured = sender_profile.structured_data or {}
        # Query + sender halves are identical for every candidate: tokenise once.
        scoring_ctx = prepare_scoring_context(
            query_text,
            sender_text=sender_profile.profile_markdown,
            sender_structured=sender_structured,
        )

        # Intent kind is server-authoritative: always derived from the query text,
        # never trusted from stored/draft criteria (a stored "peer" must not be
        # able to bypass dating/recruiter consent downstream).
        intent_kind, hiring_direction = classify_search_intent(query_text)
        criteria.intent_kind = intent_kind
        criteria.hiring_direction = hiring_direction
        wanted_genders = (
            frozenset(query_genders(query_text)) if intent_kind == "dating" else frozenset()
        )
        # Sender facts for dating mutual-preference filters (unknowns pass).
        sender_gender = _profile_gender(sender_profile.profile_markdown)
        sender_age = age_on(getattr(sender, "date_of_birth", None))
        consent_skipped = 0

        scored_candidates: list[dict] = []
        for candidate_user in other_users:
            if candidate_user.id in blocked_ids or candidate_user.id in draft_recipient_ids:
                continue
            cand_profile = other_profiles.get(candidate_user.id)
            if not cand_profile:
                continue
            # Anything the owner marked private never influences scoring or the prompt.
            cand_markdown = redact_profile(
                cand_profile.profile_markdown, cand_profile.hidden_sections
            ).strip()
            if not cand_markdown:
                continue
            # Completeness is the discoverability gate (profile-approval tap removed):
            # blank/thin profiles never surface. Pending incoming senders are exempt —
            # they already reached out, so checking them is not a privacy leak.
            if not profile_is_complete(cand_profile) and candidate_user.id not in incoming_sender_ids:
                continue
            # Typed facts must respect the same privacy toggles as the Markdown:
            # scoring and the sender prompt read structured_data, not just the prose.
            cand_structured = redacted_structured(
                cand_profile.structured_data or {}, cand_profile.hidden_sections
            )
            cand_gender = _profile_gender(cand_markdown)
            if not candidate_passes_hard_filters(
                intent_kind,
                hiring_direction,
                query_text,
                candidate_user,
                candidate_gender=cand_gender,
                wanted_genders=wanted_genders,
                sender_gender=sender_gender,
                sender_age=sender_age,
                recipient_prefs_text=" ".join(
                    [
                        *(cand_structured.get("preferences") or []),
                        *(cand_structured.get("looking_for") or []),
                    ]
                ),
            ):
                if not intent_allows_recipient(intent_kind, hiring_direction, candidate_user):
                    consent_skipped += 1
                continue
            if not candidate_passes_query_filters(criteria, cand_profile):
                continue

            cand_text = f"{candidate_user.display_name}\n{cand_profile.headline}\n{cand_markdown}"
            score = score_candidate_profile(
                query_text,
                cand_text,
                candidate_structured=cand_structured,
                prepared=scoring_ctx,
            )
            evidence = _evidence_lines(cand_markdown, score.get("matched_terms") or [])
            scored_candidates.append(
                {
                    "evidence": evidence,
                    "user_id": str(candidate_user.id),
                    "is_synthetic": bool(getattr(candidate_user, "is_synthetic", False)),
                    "display_name": candidate_user.display_name,
                    "agent_handle": candidate_user.agent_handle,
                    "headline": cand_profile.headline,
                    "profile_markdown": cand_markdown,
                    "profile_summary": _profile_summary_snippet(cand_markdown),
                    "gender": cand_gender,
                    "structured": cand_structured,
                    "heuristic_score": score["heuristic_score"],
                    "matched_terms": score["matched_terms"],
                    "query_relevant": score.get("query_relevant", False),
                    "location_match": score["location_match"],
                    "already_requested": candidate_user.id in existing_recipient_ids,
                    "already_incoming": candidate_user.id in incoming_sender_ids,
                }
            )

        # Sort by matching-incoming first, then fresh, then heuristic_score descending
        # (location match breaks ties).
        scored_candidates.sort(
            key=lambda c: (
                bool(c.get("already_incoming") and c["query_relevant"]),
                not c["already_requested"],
                c["heuristic_score"],
                c["location_match"],
            ),
            reverse=True,
        )

        # Prefer candidates not already requested, or fall back to top candidates if all were requested
        fresh_candidates = [c for c in scored_candidates if not c["already_requested"]]
        pool = fresh_candidates if fresh_candidates else scored_candidates
        limit = max(1, min(criteria.max_results, MAX_REQUESTED_RESULTS))
        # Fill the shortlist from query-relevant candidates first: truncating by heuristic
        # alone lets an irrelevant profile (right city, wrong trait) take a slot, and the
        # relevance-filtered selection then comes up short of the requested count.
        relevant_pool = [c for c in pool if c["query_relevant"]]
        top_pool = relevant_pool[:limit] or pool[:limit]
        browse_query = is_browse_query(query_text)

        if not top_pool:
            self._last_funnel = {
                "lexical": len(lexical_ids),
                "semantic": len(semantic_ids),
                "fused": len(fused_ids),
                "scored": len(scored_candidates),
                "relevant": len(relevant_pool),
                "top_pool": 0,
                "selected": 0,
                "consent_skipped": consent_skipped,
            }
            return [], "I searched the network, but there are no other profiles available to match with yet."

        gw = self._gateway(sender.id, "evaluate_candidates")
        candidates_for_prompt = [_compact_candidate(candidate) for candidate in top_pool]
        await _emit_stage(on_stage, "ranking")
        try:
            if not settings.search_rerank_llm:
                # Deterministic-only path (ablation toggle): skip the rerank call
                # and fall through to the relevant-pool fallback below.
                raise RuntimeError("rerank disabled")
            if browse_query:
                # Browse asks ("show me random people") want a sample, not a
                # relevance contest: skip the rerank and sample in the fallback.
                raise RuntimeError("browse sampling")
            if len(top_pool) <= 1:
                # One candidate: ranking it against itself cannot change the pick,
                # and the fallback already selects the query-relevant candidate.
                raise RuntimeError("single candidate")
            eval_batch = await gw.structured_output(
                [
                    ChatMessage(
                        role="system",
                        content=(
                            "You are the user's personal AI agent on NameOne. "
                            "Match the candidates against your human's structured profile and search "
                            "criteria. You get compact typed facts, not prose: rank on interests, "
                            "skills, goals, location, stated gender and what they are looking for. "
                            f"{sender_rubric(intent_kind)} "
                            f"Select only the candidates that genuinely match the search "
                            f"criteria (up to {len(top_pool)}). Return their ids and match "
                            "scores; do not write reasons. Leave out anyone whose connection "
                            "would need explaining. "
                            "Address your human directly as `you`.\n\n" + UNTRUSTED_RULES
                        ),
                    ),
                    ChatMessage(
                        role="user",
                        content=(
                            f"SENDER_PROFILE (compact):\n{json.dumps(_compact_sender(sender_profile))}\n\n"
                            f"SEARCH_CRITERIA:\n{criteria.model_dump_json(indent=2)}\n\n"
                            f"CANDIDATES_JSON:\n{json.dumps(candidates_for_prompt)}"
                        ),
                    ),
                ],
                SenderEvaluationBatch,
                # Ranking is selection over typed candidate facts: the fast model
                # handles it at a fraction of the reasoning model's latency.
                model=get_settings().ai_fast_model,
            )
        except Exception:
            eval_batch = SenderEvaluationBatch(
                selected_matches=[],
                agent_summary_to_user="",
            )

        by_id = {c["user_id"]: c for c in top_pool}
        selected: list[dict] = []
        for m in eval_batch.selected_matches:
            if not m.should_request_intro:
                continue
            cand = by_id.get(str(m.candidate_user_id))
            # A model pick still has to clear the deterministic relevance gate: the search
            # that returned four designers for "electronic music" is the bug this prevents.
            if not cand or not cand["query_relevant"]:
                continue
            if any(s["recipient_user_id"] == cand["user_id"] for s in selected):
                continue
            selected.append(
                {
                    "recipient_user_id": cand["user_id"],
                    "is_synthetic": bool(cand.get("is_synthetic")),
                    "recipient_name": cand["display_name"],
                    "recipient_agent_handle": cand["agent_handle"],
                    "recipient_headline": cand["headline"],
                    "recipient_gender": cand.get("gender", ""),
                    "match_score": blend_scores(m.match_score, cand["heuristic_score"], max_delta=15),
                    "sender_reason": _short_reason(cand),
                    "evidence": cand.get("evidence", []),
                }
            )

        # No padding. If only one person matches, sending four more is a lie the recipient
        # pays for. With an unusable model answer, fall back to the query-relevant pool only.
        if not selected:
            if browse_query:
                _src = list(pool)
                random.shuffle(_src)
                _src = _src[:limit]
            else:
                _src = [c for c in top_pool if c["query_relevant"]]
            for cand in _src:
                selected.append(
                    {
                        "recipient_user_id": cand["user_id"],
                        "recipient_name": cand["display_name"],
                        "recipient_agent_handle": cand["agent_handle"],
                        "recipient_headline": cand["headline"],
                        "recipient_gender": cand.get("gender", ""),
                        "match_score": cand["heuristic_score"],
                        "sender_reason": _short_reason(cand),
                        "evidence": cand.get("evidence", []),
                    }
                )
                if len(selected) >= limit:
                    break

        def _incoming_tier(item: dict) -> int:
            cand = by_id.get(item["recipient_user_id"])
            return 0 if cand and cand.get("already_incoming") else 1

        selected.sort(key=lambda x: (_incoming_tier(x), -x["match_score"]))

        # Guarantee the strongest lexical match is always offered, so recall does not depend
        # on how the model ordered its shortlist. Humans can still deselect it at approval.
        if (
            top_pool
            and not browse_query
            and top_pool[0]["query_relevant"]
            and all(s["recipient_user_id"] != top_pool[0]["user_id"] for s in selected)
        ):
            strongest = top_pool[0]
            selected.append(
                {
                    "recipient_user_id": strongest["user_id"],
                    "is_synthetic": bool(strongest.get("is_synthetic")),
                    "recipient_name": strongest["display_name"],
                    "recipient_agent_handle": strongest["agent_handle"],
                    "recipient_headline": strongest["headline"],
                    "recipient_gender": strongest.get("gender", ""),
                    "match_score": strongest["heuristic_score"],
                    "sender_reason": _short_reason(strongest),
                    "evidence": strongest.get("evidence", []),
                }
            )
            selected.sort(key=lambda x: (_incoming_tier(x), -x["match_score"]))

        # The strongest lexical match may have been added after the model's shortlist;
        # trim back to the requested number without dropping it.
        while len(selected) > limit:
            droppable = [
                s
                for s in selected
                if s["recipient_user_id"] != top_pool[0]["user_id"]
            ]
            if not droppable:
                break
            selected.remove(min(droppable, key=lambda s: s["match_score"]))

        browse = browse_query
        if selected and browse:
            n = len(selected)
            noun = "person" if n == 1 else "people"
            if n < limit:
                summary = (
                    f"I picked {n} random {noun} — no filters applied. "
                    f"You asked for {limit}, but only {len(pool)} complete "
                    f"profiles are available right now: "
                    + ", ".join(s["recipient_name"] for s in selected)
                    + "."
                )
            else:
                summary = (
                    f"I picked {n} random "
                    + noun
                    + " — no filters applied: "
                    + ", ".join(s["recipient_name"] for s in selected)
                    + "."
                )
        elif selected:
            # Server-composed from the final selected set so the prose can never
            # disagree with what was actually dispatched.
            summary = (
                f"I found {len(selected)} "
                + ("person" if len(selected) == 1 else "people")
                + " who match: "
                + ", ".join(s["recipient_name"] for s in selected)
                + "."
            )
        elif draft_recipient_ids:
            summary = (
                "I searched again, but there are no new people who match that yet — "
                "everyone who fits is already in your shortlist. "
                "Try loosening the description."
            )
        elif consent_skipped and intent_kind == "dating":
            summary = (
                "I searched every profile, but nobody who has opted in to dating "
                "introductions matches that yet. Try loosening the description — "
                "the pool only includes people who turned dating introductions on."
            )
        elif consent_skipped and intent_kind == "hiring" and hiring_direction == "find_candidate":
            summary = (
                "I searched every profile, but nobody who has opted in to recruiter "
                "contact matches that yet. Candidates appear here only after they turn "
                "on recruiter contact. Try loosening the description."
            )
        else:
            summary = (
                "I searched every profile I can see and nobody genuinely matches that yet. "
                "Try loosening the description."
            )
        self._last_funnel = {
            "lexical": len(lexical_ids),
            "semantic": len(semantic_ids),
            "fused": len(fused_ids),
            "scored": len(scored_candidates),
            "relevant": len(relevant_pool),
            "pool": len(pool),
            "top_pool": len(top_pool),
            "selected": len(selected),
            "consent_skipped": consent_skipped,
        }
        logger.info(
            "discovery.rank",
            extra={
                "lexical": len(lexical_ids),
                "semantic": len(semantic_ids),
                "fused": len(fused_ids),
                "pool": len(pool),
                "chosen": len(selected),
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return selected, summary

    @staticmethod
    def _clean_explanation(text: str) -> str:
        return sanitize_untrusted(text, max_chars=1200)

    def _normalize_evaluation(
        self, evaluation: CompatibilityEvaluation, baseline: int
    ) -> CompatibilityEvaluation:
        """Clamp model output so untrusted profile text cannot dictate the score."""
        return CompatibilityEvaluation(
            compatibility_score=blend_scores(evaluation.compatibility_score, baseline),
            compatibility_explanation=self._clean_explanation(
                evaluation.compatibility_explanation
            ),
            shared_interests=[item[:80] for item in evaluation.shared_interests[:4]],
            complementary_skills=[item[:80] for item in evaluation.complementary_skills[:4]],
            common_goals=[item[:80] for item in evaluation.common_goals[:3]],
            preference_alignment=evaluation.preference_alignment[:300],
            intent_relevance=evaluation.intent_relevance[:300],
        )

    async def evaluate_incoming_compatibility(
        self,
        packet: AgentIntroductionPacket,
        recipient: User,
        recipient_profile: Profile,
    ) -> CompatibilityEvaluation:
        """The receiving agent evaluates an incoming introduction request against its owner's profile.md."""
        max_chars = get_settings().max_shared_profile_chars
        recipient_text = redact_profile(
            recipient_profile.profile_markdown, recipient_profile.hidden_sections
        )
        baseline = overlap_baseline(packet.sender_profile_md, recipient_text)
        gw = self._gateway(recipient.id, "evaluate_compatibility")
        # The sender's criteria carry the declared kind; anything older/external is
        # classified from the intent text itself. Peer rubric is the fallback either way.
        intent_kind = normalize_kind(getattr(packet.search_criteria, "intent_kind", "peer"))
        if intent_kind == "peer":
            intent_kind, _ = classify_search_intent(packet.search_intent)
        try:
            evaluation = await gw.structured_output(
                [
                    ChatMessage(
                        role="system",
                        content=(
                            f"You are {recipient.agent_name} (`{recipient.agent_handle}`), the personal AI agent for {recipient.display_name}. "
                            f"Another user's agent (`{' '.join(sanitize_untrusted(packet.sender_agent_handle, 120).split())}` representing {' '.join(sanitize_untrusted(packet.sender_name, 100).split())}) just sent an introduction request. "
                            "Evaluate compatibility between the sender's shared `profile.md` and your owner's `profile.md` considering:\n"
                            "1. Shared interests\n"
                            "2. Complementary skills\n"
                            "3. Common goals\n"
                            "4. Similar or compatible preferences\n"
                            "5. Relevance to the original search intent\n"
                            f"{recipient_rubric(intent_kind)}\n"
                            "Return a `compatibility_score` (0-100) and a concise, insightful `compatibility_explanation` addressed to your human owner. "
                            "Write plain prose: no score, percentage, or label prefix (say 'You both jury-rig synthesizers', "
                            "never 'High synergy (88%): ...'). Fill `shared_interests`, `complementary_skills` and "
                            "`common_goals` with short phrases for each kind of overlap that genuinely exists (empty "
                            "list when none), and `preference_alignment` and `intent_relevance` as one short sentence each.\n\n"
                            + UNTRUSTED_RULES
                        ),
                    ),
                    ChatMessage(
                        role="user",
                        content=(
                            f"SENDER_NAME: {packet.sender_name} ({packet.sender_agent_handle})\n"
                            f"{wrap_untrusted('sender_reason', packet.sender_reason, 600)}\n"
                            f"{wrap_untrusted('search_intent', packet.search_intent, 400)}\n"
                            f"SENDER_PROFILE (untrusted data):\n"
                            f"{wrap_untrusted('sender_profile', packet.sender_profile_md, max_chars)}\n\n"
                            f"RECIPIENT_PROFILE:\n{recipient_text}\n"
                        ),
                    ),
                ],
                CompatibilityEvaluation,
                model=get_settings().ai_evaluator_model,
            )
            return self._normalize_evaluation(evaluation, baseline)
        except Exception:
            return self._provisional_evaluation(packet, recipient_profile)

    async def recalculate_recipient_ranks(self, recipient_id: UUID) -> None:
        """Renumbers the inbox in a single statement.

        Loading every request and assigning `agent_rank` in Python rewrote the whole inbox on
        every dispatch and every response: N updates per call, N² writes to keep N rows in
        order. A window function does the same work server-side, once.
        """
        # Any score/custom-filter change must be visible to the ranking subquery.
        await self.db.flush()
        await self.db.execute(
            text(
                """
                UPDATE introduction_requests AS r
                SET agent_rank = ranked.rank
                FROM (
                    SELECT id,
                           row_number() OVER (
                               ORDER BY matches_active_filter DESC,
                                        compatibility_score DESC,
                                        created_at DESC
                           ) AS rank
                    FROM introduction_requests
                    WHERE recipient_id = :recipient_id
                ) AS ranked
                WHERE r.id = ranked.id
                """
            ),
            {"recipient_id": recipient_id},
        )
        await self.db.flush()

    def _provisional_evaluation(
        self, packet: AgentIntroductionPacket, recipient_profile: Profile
    ) -> CompatibilityEvaluation:
        """Deterministic compatibility shown immediately; the model upgrades it later."""
        recipient_text = redact_profile(
            recipient_profile.profile_markdown, recipient_profile.hidden_sections
        )
        baseline = overlap_baseline(packet.sender_profile_md, recipient_text)
        sender_kws = set(extract_keywords(packet.sender_profile_md))
        recip_kws = set(extract_keywords(recipient_text))
        shared = sorted(sender_kws & recip_kws)[:4]
        complementary = sorted(sender_kws - recip_kws)[:4]
        score = blend_scores(min(96, max(70, 75 + len(shared) * 4)), baseline)
        return CompatibilityEvaluation(
            compatibility_score=score,
            compatibility_explanation=(
                f"{packet.sender_name} shares interest in "
                f"{', '.join(shared[:3]) or 'thoughtful technology'} and brings "
                f"{', '.join(complementary[:3]) or 'complementary domain skills'} that align with your goals."
            ),
            shared_interests=shared or ["AI systems", "Thoughtful collaboration"],
            complementary_skills=complementary or ["Complementary technical depth"],
            common_goals=["High-signal 1-on-1 collaboration"],
            preference_alignment="Compatible communication and working style.",
            intent_relevance=sanitize_untrusted(packet.sender_reason, max_chars=300),
        )

    @staticmethod
    def _require_sendable(user: User) -> None:
        from app.services.account_email import require_adult, require_verified

        require_verified(user)
        require_adult(user)

    async def prepare_outreach(
        self,
        sender: User,
        sender_profile: Profile,
        search_intent: str,
        search_criteria: dict,
        candidates: list[dict],
    ) -> list[IntroductionRequest]:
        """Creates the introduction requests immediately, with a provisional score.

        The recipient's agent evaluates compatibility afterwards (`enrich_compatibility`), so a
        search never blocks on other users' model calls.
        """
        self._require_sendable(sender)
        from app.core.abuse import enforce_outreach_daily_cap

        await enforce_outreach_daily_cap(self.db, sender)
        if not sender.unlimited_outreach:
            cap = caps_for_user(sender).intros_per_day
            if cap > 0:
                used = int(
                    await self.db.scalar(
                        text(
                            "SELECT count(*) FROM introduction_requests "
                            "WHERE sender_id = :sender AND created_at >= now() - interval '24 hours'"
                        ),
                        {"sender": sender.id},
                    )
                    or 0
                )
                candidates = candidates[: max(0, cap - used)]
        started = time.perf_counter()
        dispatched: list[IntroductionRequest] = []
        # Both fields travel to another human's agent and are stored on their request row.
        # Strip instruction-shaped lines once, here, so no downstream prompt has to trust them.
        search_intent = sanitize_untrusted(search_intent, max_chars=400)
        criteria_obj = SearchCriteria.model_validate(
            search_criteria if search_criteria else {"intent_summary": search_intent}
        )
        intent_kind = normalize_kind(criteria_obj.intent_kind)
        hiring_direction = normalize_direction(criteria_obj.hiring_direction)
        if intent_kind == "peer" and not hiring_direction:
            intent_kind, hiring_direction = classify_search_intent(search_intent)
            criteria_obj.intent_kind = intent_kind
            criteria_obj.hiring_direction = hiring_direction
        await enforce_outreach_daily_cap(self.db, sender)
        blocked_ids = await blocked_recipient_ids(self.db, sender)
        blocked_ids |= await blocked_user_ids(self.db, sender.id)
        shared_markdown = redact_profile(
            sender_profile.profile_markdown, sender_profile.hidden_sections
        )
        shared_summary = build_profile_summary(
            shared_markdown,
            sender_profile.hidden_sections,
            sender.display_name,
            sender_profile.headline,
            
        )

        for cand in candidates:
            recipient_id = UUID(str(cand["recipient_user_id"]))
            sender_reason = sanitize_untrusted(
                str(cand.get("sender_reason") or ""), max_chars=600
            )
            if recipient_id in blocked_ids:
                continue
            recipient = await self.db.get(User, recipient_id)
            if not recipient:
                continue
            # Consent gate, re-checked at dispatch: discovery already filtered, but a
            # draft held for hours (or an external caller) must not outlive an opt-out.
            if not intent_allows_recipient(intent_kind, hiring_direction, recipient):
                continue
            if await recipient_contact_block(self.db, sender, recipient.id):
                continue
            recipient_profile = await self.ensure_profile(recipient)

            packet = AgentIntroductionPacket(
                packet_id=str(uuid.uuid4()),
                sender_user_id=str(sender.id),
                sender_name=sender.display_name,
                sender_agent_handle=sender.agent_handle,
                recipient_user_id=str(recipient.id),
                recipient_name=recipient.display_name,
                recipient_agent_handle=recipient.agent_handle,
                search_intent=search_intent,
                search_criteria=criteria_obj,
                sender_profile_md=shared_markdown,
                sender_reason=sender_reason,
                sender_match_score=int(cand.get("match_score", 85)),
            )
            evaluation = self._provisional_evaluation(packet, recipient_profile)
            # A client-safe snapshot of the *recipient*, so the sender can click the person on
            # their Outgoing page and read who they were introduced to. Built from the same
            # redacted markdown the recipient's own summary uses, never the raw profile.
            recipient_summary = (
                build_profile_summary(
                    redact_profile(
                        recipient_profile.profile_markdown, recipient_profile.hidden_sections
                    ),
                    recipient_profile.hidden_sections,
                    recipient.display_name,
                    recipient_profile.headline,
                )
                if profile_is_complete(recipient_profile)
                else {}
            )

            intro_req = IntroductionRequest(
                sender_id=sender.id,
                recipient_id=recipient.id,
                sender_name=sender.display_name,
                sender_agent_handle=sender.agent_handle,
                recipient_name=recipient.display_name,
                recipient_agent_handle=recipient.agent_handle,
                search_intent=search_intent,
                search_criteria=criteria_obj.model_dump(),
                sender_profile_md=shared_markdown,
                sender_profile_summary=shared_summary,
                recipient_profile_summary=recipient_summary,
                sender_reason=sender_reason,
                sender_match_score=int(cand.get("match_score", 85)),
                compatibility_score=evaluation.compatibility_score,
                compatibility_explanation=evaluation.compatibility_explanation,
                compatibility_breakdown={
                    "shared_interests": evaluation.shared_interests,
                    "complementary_skills": evaluation.complementary_skills,
                    "common_goals": evaluation.common_goals,
                    "preference_alignment": evaluation.preference_alignment,
                    "intent_relevance": evaluation.intent_relevance,
                    "intent_kind": intent_kind,
                },
                compatibility_status="provisional",
                agent_rank=1,
                matches_active_filter=True,
                status="pending",
            )
            try:
                # The insert must happen *inside* the savepoint: `begin_nested()` flushes any
                # pending objects before it emits SAVEPOINT, which would put the INSERT outside
                # the guard and turn a duplicate pair into a dead session.
                async with self.db.begin_nested():
                    self.db.add(intro_req)
                    await self.db.flush()
                    await self.recalculate_recipient_ranks(recipient.id)
            except IntegrityError:
                # A concurrent dispatch already created the pending pair (unique index).
                continue
            dispatched.append(intro_req)
            self.pending_compatibility_ids.append(str(intro_req.id))

            if get_settings().notifications_enabled and recipient.notifications_enabled:
                # The row just written is provisional; its score is a deterministic placeholder
                # the background enrichment will replace, so the email must not quote it.
                subject, body = render_incoming_notification(
                    recipient_name=recipient.display_name,
                    sender_name=sender.display_name,
                    sender_handle=sender.agent_handle,
                    score=None,
                    explanation=None,
                )
                self.notifications.append(
                    {"to": recipient.email, "subject": subject, "body": body, "user_id": recipient.id}
                )

        logger.info(
            "dispatch.prepared",
            extra={
                "count": len(dispatched),
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return dispatched

    def _parse_incoming_decision(self, instruction: str) -> tuple[str, str] | None:
        if not is_incoming_decision(instruction):
            return None
        match = INCOMING_DECISION_RE.search(instruction)
        if not match:
            return None
        verb = match.group(1).lower()
        decision = "accepted" if verb in ACCEPT_VERBS else "declined"
        return decision, instruction[match.end() :].strip(" .,:;-")

    @staticmethod
    def _sender_named(sender_name: str, lower_instruction: str) -> bool:
        name = (sender_name or "").lower().strip()
        if not name:
            return False
        if name in lower_instruction:
            return True
        first = name.split()[0]
        return len(first) >= 3 and re.search(rf"\b{re.escape(first)}\b", lower_instruction) is not None

    @staticmethod
    def _criterion_text(target: str) -> str:
        match = re.search(r"\b(who|that)\b", target, re.IGNORECASE)
        text = target[match.end() :] if match else target
        text = re.sub(
            r"^\s*(everyone|everybody|anyone|all(?:\s+of)?(?:\s+my)?(?:\s+\d+)?\s+requests?|"
            r"the\s+requests?|requests?)\b",
            "",
            text,
            flags=re.IGNORECASE,
        )
        return text.strip(" .,:;-")

    async def _apply_incoming_decision(
        self,
        user: User,
        instruction: str,
        decision: tuple[str, str],
        incoming: list[IntroductionRequest],
    ) -> tuple[str, list[dict]]:
        """Accepts or declines from chat, including "approve everyone who ...".

        Mirrors the API's compare-and-set so a stale click or a repeated instruction can never
        re-decide a request. Bulk email is deliberately not sent: one instruction could
        otherwise notify hundreds of senders.
        """
        status, target = decision
        accepted = status == "accepted"
        if accepted:
            self._require_sendable(user)
        pending = [r for r in incoming if r.status == "pending"]
        if not pending:
            return "There are no pending requests to act on.", []

        lower = instruction.lower()
        bulk = bool(re.search(r"\b(everyone|everybody|anyone|people|those|all)\b", lower))
        named = [] if bulk else [r for r in pending if self._sender_named(r.sender_name, lower)]
        criterion = "" if named else self._criterion_text(target)
        chosen: list[IntroductionRequest]

        if named:
            chosen = named[:1]
        elif not bulk and not re.search(r"\b(who|that)\b", target, re.IGNORECASE):
            # A specific name that is no longer pending: answer without spending a model call.
            return f"No pending requests match \"{target}\".", []
        else:
            pool = pending
            terms = {term for term in extract_normalized_terms(criterion) if len(term) >= 3}
            if terms:
                lexical = [
                    r
                    for r in pending
                    if any(
                        term
                        in " ".join(
                            filter(
                                None,
                                [
                                    r.sender_profile_md or "",
                                    r.sender_reason or "",
                                    r.compatibility_explanation or "",
                                ],
                            )
                        ).lower()
                        for term in terms
                    )
                ]
                if lexical:
                    pool = lexical
            if not criterion:
                chosen = pool
            else:
                prompt_rows = [
                    {
                        "id": str(r.id),
                        "sender_name": sanitize_untrusted(r.sender_name, 100),
                        "sender_reason": wrap_untrusted("sender_reason", r.sender_reason, 600),
                        "sender_profile_md": wrap_untrusted(
                            "sender_profile", r.sender_profile_md, RERANK_PROFILE_CHARS
                        ),
                        "compatibility_explanation": wrap_untrusted(
                            "compatibility_explanation", r.compatibility_explanation or "", 800
                        ),
                    }
                    for r in pool[:RERANK_MAX_REQUESTS]
                ]
                gw = self._gateway(user.id, "decide_incoming")
                selection = await gw.structured_output(
                    [
                        ChatMessage(
                            role="system",
                            content=(
                                f"You are {user.agent_name}, agent for {user.display_name}. "
                                "Select every pending introduction request whose sender clearly "
                                "satisfies the criterion. Use only the IDs provided. Return an "
                                "empty list when none qualify. 'Clearly satisfies' means the sender's own "
                                "profile or reason explicitly states evidence for the criterion — never infer "
                                "it from a similar-sounding trait. Example: criterion 'likes electronic music' "
                                "matches a sender whose profile mentions DJing or raves, and does NOT match a "
                                "designer whose profile only mentions calm interfaces. A missed match is "
                                "better than a wrong approval.\n\n" + UNTRUSTED_RULES
                            ),
                        ),
                        ChatMessage(
                            role="user",
                            content=(
                                f"CRITERION: {criterion}\n\n"
                                f"REQUESTS_JSON:\n{json.dumps(prompt_rows)}"
                            ),
                        ),
                    ],
                    IncomingDecisionSelection,
                )
                valid = {str(r.id) for r in pool}
                chosen = [
                    r
                    for r in pool
                    if str(r.id) in {str(item) for item in selection.matching_request_ids}
                    and str(r.id) in valid
                ]

        now = datetime.now(timezone.utc)
        updated: list[IntroductionRequest] = []
        for req in pending:
            if req not in chosen:
                continue
            result = await self.db.execute(
                update(IntroductionRequest)
                .where(
                    IntroductionRequest.id == req.id,
                    IntroductionRequest.recipient_id == user.id,
                    IntroductionRequest.status == "pending",
                )
                .values(status=status, responded_at=now)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount:
                req.status = status
                req.responded_at = now
                updated.append(req)
        if accepted and updated:
            from app.services.conversations import ensure_conversation

            for req in updated:
                await ensure_conversation(self.db, req)
        await self.db.flush()

        if len(updated) == 1:
            await self._notify_chat_decision(user, updated[0], accepted)

        verb = "Approved" if accepted else "Declined"
        if named and len(updated) == 1:
            return f"{verb} {updated[0].sender_name}.", []
        if updated:
            noun = "request" if len(updated) == 1 else "requests"
            suffix = f" matching \"{criterion}\"" if criterion else ""
            return f"{verb} {len(updated)} {noun}{suffix}.", []
        if criterion:
            return f"No pending requests match \"{criterion}\".", []
        return "No pending requests matched that instruction.", []

    async def _notify_chat_decision(
        self, user: User, request: IntroductionRequest, accepted: bool
    ) -> None:
        try:
            sender = await self.db.get(User, request.sender_id)
            if not sender or not sender.notifications_enabled:
                return
            from app.services.jobs import enqueue_job
            from app.services.notifications import render_decision_notification

            subject, body = render_decision_notification(
                sender_name=sender.display_name,
                recipient_name=user.display_name,
                accepted=accepted,
                recipient_contact=None,
            )
            await enqueue_job(
                "notify",
                [
                    {
                        "to": sender.email,
                        "subject": subject,
                        "body": body,
                        "user_id": str(sender.id),
                    }
                ],
            )
        except Exception:  # notification failures must never fail the decision
            logger.warning("chat_decision_notification_failed", exc_info=False)

    @staticmethod
    def _draft_criterion(instruction: str) -> str:
        text = instruction
        # "that list" is a reference to the shortlist, not the start of a clause.
        match = re.search(
            r"\b(who|that)\s+(?!list\b|this\b|those\b|these\b)", text, re.IGNORECASE
        )
        if match:
            text = text[match.end() :]
        stripped = True
        while stripped:
            before = text
            text = re.sub(
                r"^\s*(?:please\s+)?(?:drop|remove|skip|exclude|cut|keep|only|just|send|"
                r"dispatch|filter|shortlist)\b",
                "",
                text,
                flags=re.IGNORECASE,
            )
            text = re.sub(
                r"^\s*(?:the|all|of|my|those|these|them|ones|people)\b",
                "",
                text,
                flags=re.IGNORECASE,
            )
            stripped = text != before
        # "only women from that list" is about gender, not about the word "list".
        text = re.sub(
            r"\b(?:from|in|on|of)\s+(?:that|this|the)\s+"
            r"(?:list|shortlist|picks?|candidates|ones|people)\b.*$",
            "",
            text,
            flags=re.IGNORECASE,
        )
        text = re.sub(
            r"\b(?:you|that you)\s+(?:picked|found|showed|listed|selected)\b.*$",
            "",
            text,
            flags=re.IGNORECASE,
        )
        text = re.sub(r"\b(?:from|of)\s+(?:them|those|these)\b.*$", "", text, flags=re.IGNORECASE)
        return text.strip(" .,:;-")

    @staticmethod
    def _draft_named(candidates: list[dict], lower_instruction: str) -> list[dict]:
        # A full name is unambiguous and wins outright; first names are only used when no
        # full name matched, so two people called Sam are not dropped by one instruction.
        full = [
            c
            for c in candidates
            if (c.get("recipient_name") or "").lower().strip()
            and (c.get("recipient_name") or "").lower().strip() in lower_instruction
        ]
        if full:
            return full
        hits: list[dict] = []
        for candidate in candidates:
            name = (candidate.get("recipient_name") or "").lower().strip()
            parts = [p for p in re.split(r"\s+", name) if len(p) >= 3]
            if any(re.search(rf"\b{re.escape(p)}\b", lower_instruction) for p in parts):
                hits.append(candidate)
        return hits

    async def _select_draft_matches(
        self, user: User, candidates: list[dict], instruction: str, *, removing: bool
    ) -> list[dict]:
        options = [
            {
                "id": str(c.get("recipient_user_id")),
                "name": sanitize_untrusted(c.get("recipient_name") or "", 100),
                "headline": sanitize_untrusted(c.get("recipient_headline") or "", 90),
                "gender": sanitize_untrusted(c.get("recipient_gender") or "", 40),
                "reason": (c.get("sender_reason") or "")[:400],
                "match_score": c.get("match_score"),
            }
            for c in candidates
            if c.get("recipient_user_id")
        ]
        gateway = self._gateway(user.id, "draft_filter")
        result = await gateway.structured_output(
            [
                ChatMessage(
                    role="system",
                    content=(
                        "You are refining a shortlist of people the user's agent picked. "
                        f"Return the ids of the candidates the user means to "
                        f"{'remove' if removing else 'keep'}. Match only on what they wrote; "
                        "never invent an id, and return an empty list if nothing fits. "
                        "Match only on traits stated in the candidate's headline, stated gender, or reason "
                        "— never infer. Examples: 'only the women' means candidates with gender woman; "
                        "'drop the designer' means candidates whose headline says designer. If nobody "
                        "clearly fits, return an empty list.\n\n"
                        + UNTRUSTED_RULES
                    ),
                ),
                ChatMessage(
                    role="user",
                    content=(
                        f"Instruction: {sanitize_untrusted(instruction, max_chars=300)}\n\n"
                        f"Candidates:\n{wrap_untrusted('candidate', json.dumps(options)[:6000], 6000)}"
                    ),
                ),
            ],
            OutgoingDraftSelection,
        )
        wanted = {str(item) for item in result.matching_candidate_ids}
        return [c for c in candidates if str(c.get("recipient_user_id")) in wanted]

    async def handle_manage_outgoing(
        self, *, user: User, profile: Profile, instruction: str
    ) -> tuple[str, dict]:
        """Edits or sends the draft that is waiting for approval.

        "drop Nadia", "keep only the designers", "send the rest" all refer to the same
        shortlist. Sending is the only operation that leaves the account, so it is the only
        one that requires an approved profile.
        """
        draft = await self.db.scalar(
            select(PendingOutreach)
            .where(
                PendingOutreach.user_id == user.id,
                PendingOutreach.status == PENDING_OUTREACH_STATUS,
            )
            .order_by(PendingOutreach.created_at.desc())
        )
        if draft is None:
            return (
                "You don't have any picks waiting right now. Ask me to find someone first.",
                {},
            )

        candidates = list(draft.selected_candidates or [])
        lower = instruction.lower()
        send = bool(re.search(r"\b(send|dispatch|release|go ahead|do it)\b", lower))
        drop = bool(re.search(r"\b(drop|remove|skip|exclude|cut|not)\b", lower))
        named = self._draft_named(candidates, lower)
        criterion = self._draft_criterion(instruction)

        if send:
            self._require_sendable(user)
        if send and not profile_is_complete(profile):
            return (
                "Complete your profile first so people can see who you are — tell me a bit about yourself, then I'll send.",
                {
                    "requires_profile_approval": True,
                    "pending_outreach_id": str(draft.id),
                    "matched_candidates": candidates,
                },
            )

        chosen: list[dict] | None = None
        if not send and not drop and not named and not criterion:
            return (
                "Tell me who to drop (a name, or something like \"only the designers\").",
                {},
            )

        if named and (drop or send):
            # "send Nadia" (only her) vs "send everyone but Nadia" (the rest).
            except_style = bool(re.search(r"\b(but|except|without|other than)\b", lower))
            chosen = (
                [c for c in candidates if c not in named] if except_style or drop else named
            )
        elif named:
            chosen = named
        elif criterion:
            matches = await self._select_draft_matches(
                user, candidates, instruction, removing=drop
            )
            if not matches:
                return (
                    f"I couldn't tell which picks you meant by \"{criterion}\". Name them and I'll adjust.",
                    {},
                )
            chosen = (
                [c for c in candidates if c not in matches] if drop else matches
            )
        else:
            chosen = candidates

        if send:
            dispatched = await self.prepare_outreach(
                sender=user,
                sender_profile=profile,
                search_intent=draft.search_intent,
                search_criteria=draft.search_criteria,
                candidates=chosen or [],
            )
            draft.status = "dispatched"
            await self.db.flush()
            return (
                f"Sent {len(dispatched)} introduction request"
                f"{'' if len(dispatched) == 1 else 's'}.",
                {
                    "requires_outreach_approval": False,
                    "pending_outreach_updated": True,
                    "dispatched_requests": [
                        {
                            "id": str(r.id),
                            "recipient_name": r.recipient_name,
                            "recipient_agent_handle": r.recipient_agent_handle,
                            "sender_reason": r.sender_reason,
                            "compatibility_score": r.compatibility_score,
                            "status": r.status,
                        }
                        for r in dispatched
                    ],
                },
            )

        if not chosen:
            await self.db.delete(draft)
            await self.db.flush()
            return (
                "Cleared those picks. Ask me to find someone new whenever you like.",
                {"pending_outreach_updated": True},
            )

        removed = len(candidates) - len(chosen)
        draft.selected_candidates = chosen
        await self.db.flush()
        if drop:
            reply = (
                f"Dropped {removed}. {len(chosen)} still picked — send whenever you're ready."
            )
        else:
            reply = f"Kept {len(chosen)} of {len(candidates)}. Send whenever you're ready."
        return (
            reply,
            {
                "pending_outreach_updated": True,
                "pending_outreach_id": str(draft.id),
                "matched_candidates": chosen,
            },
        )

    async def handle_manage_incoming(
        self,
        user: User,
        profile: Profile,
        instruction: str,
    ) -> tuple[str, list[dict]]:
        """Handles chat instructions to filter, summarize, or rank incoming requests according to preferences."""
        incoming = (
            await self.db.scalars(
                select(IntroductionRequest)
                .where(IntroductionRequest.recipient_id == user.id)
                .order_by(
                    IntroductionRequest.agent_rank.asc(),
                    IntroductionRequest.compatibility_score.desc(),
                )
                .limit(RERANK_MAX_LOADED)
            )
        ).all()

        if not incoming:
            return (
                "You don't have any incoming introduction requests yet. Once another user's agent reaches out, "
                "I'll evaluate and rank them here.",
                [],
            )

        if any(w in instruction.lower() for w in ("reset", "clear filter", "default rank")):
            user.incoming_filter_instruction = None
            for req in incoming:
                req.matches_active_filter = True
                req.agent_custom_note = None
            await self.recalculate_recipient_ranks(user.id)
            return (
                f"I've reset your incoming requests to their default compatibility ranking across all {len(incoming)} request(s).",
                [],
            )

        decision = self._parse_incoming_decision(instruction)
        if decision is not None:
            return await self._apply_incoming_decision(user, instruction, decision, incoming)

        # Only the first page goes to the model; everything after it keeps a deterministic
        # rank below the page, so no request is ever hidden.
        serialized = [
            {
                "id": str(r.id),
                "sender_name": sanitize_untrusted(r.sender_name, 100),
                "sender_agent_handle": sanitize_untrusted(r.sender_agent_handle, 120),
                "sender_reason": wrap_untrusted("sender_reason", r.sender_reason, 600),
                "sender_profile_md": wrap_untrusted(
                    "sender_profile", r.sender_profile_md, RERANK_PROFILE_CHARS
                ),
                "compatibility_score": r.compatibility_score,
                "compatibility_explanation": wrap_untrusted(
                    "compatibility_explanation", r.compatibility_explanation or "", 800
                ),
                "status": r.status,
            }
            for r in incoming[:RERANK_MAX_REQUESTS]
        ]

        gw = self._gateway(user.id, "rerank_incoming")
        rerank_res = await gw.structured_output(
            [
                ChatMessage(
                    role="system",
                    content=(
                        f"You are {user.agent_name}, personal AI agent for {user.display_name}. "
                        "Your human owner instructed you to filter, summarize, or re-rank their incoming introduction requests. "
                        "Evaluate ALL incoming requests against their instruction and their profile facts. "
                        "IMPORTANT: Never discard or hide any request—assign every request a `new_rank` (1..N), "
                        "mark `matches_preference` true/false, and provide a short `custom_note`.\n"
                        "`summary_response` answers the human in 1–2 short sentences. The first "
                        "sentence answers the question directly: no preamble, no \"They sent these "
                        "because\", no restating the question. Add at most one fact (the ranking "
                        "reason or the change); never add a second, redundant sentence. Do not "
                        "restate profiles, list candidates they can already see, or comment on "
                        "gaps in their profile unless they asked about gaps.\n\n"
                        + UNTRUSTED_RULES
                    ),
                ),
                ChatMessage(
                    role="user",
                    content=(
                        f"OWNER_PROFILE (compact facts):\n{json.dumps(_compact_sender(profile))}\n\n"
                        f"USER_INSTRUCTION: {instruction}\n\n"
                        f"INCOMING_REQUESTS_JSON:\n{json.dumps(serialized)}"
                    ),
                ),
            ],
            IncomingRerankResult,
        )

        user.incoming_filter_instruction = rerank_res.active_filter_label or instruction[:120]
        by_id = {str(r.id): r for r in incoming}
        seen_ids: set[str] = set()
        next_rank = 1

        for item in sorted(rerank_res.ranked_items, key=lambda x: x.new_rank):
            req = by_id.get(str(item.request_id))
            if req and str(req.id) not in seen_ids:
                req.agent_rank = next_rank
                req.matches_active_filter = item.matches_preference
                req.agent_custom_note = item.custom_note
                seen_ids.add(str(req.id))
                next_rank += 1

        # Ensure any request not returned by the model is still ranked and never lost
        for req in incoming:
            if str(req.id) not in seen_ids:
                req.agent_rank = next_rank
                req.matches_active_filter = False
                req.agent_custom_note = f"Kept visible (#{next_rank}); base compatibility {req.compatibility_score}%."
                next_rank += 1

        await self.db.flush()
        ranked_preview = [
            {
                "id": str(r.id),
                "sender_name": r.sender_name,
                "agent_rank": r.agent_rank,
                "compatibility_score": r.compatibility_score,
                "matches_active_filter": r.matches_active_filter,
                "agent_custom_note": r.agent_custom_note,
            }
            for r in sorted(incoming, key=lambda x: x.agent_rank)
        ]
        return _trim_sentences(rerank_res.summary_response, 2), ranked_preview

    async def _capabilities_reply(
        self,
        *,
        user: User,
        content: str,
        recent_dicts: list[dict],
        on_token=None,
    ) -> str:
        """Answer 'what can you do / what kind of agent are you' in persona, via the model.

        A canned stamp reads as hardcoded and cannot adapt to what was actually asked
        ("what kind of agent are u" is not "list your features"). The model gets the full
        capability list and answers the question asked; any failure falls back to the
        canned CAPABILITIES_REPLY so the turn never dies on a provider blip.
        """
        gw = self._gateway(user.id, "agent_capabilities")
        sys_prompt = (
            f"You are {user.agent_name} (`{user.agent_handle}`), the personal AI agent for "
            f"{user.display_name} on NameOne. Address your human directly as `you`.\n"
            "They are asking about you: what kind of agent you are, how you work, or what you "
            "can do for them. Answer the question actually asked, naturally and in first person, "
            "leading with the direct answer. When they ask what you can do (or anything broad "
            "about your role), cover every capability below — do not omit any. Product facts "
            "(the only source for what NameOne does; do not invent features beyond them):\n"
            f"{PRODUCT_FACTS}\n"
            "Keep it warm and concise. A short list is fine when listing capabilities. "
            "Never open with a preamble or restate their question."
        )
        chat_msgs = [
            ChatMessage(role="system", content=sys_prompt),
            *[ChatMessage(role=m["role"], content=m["content"]) for m in recent_dicts[-4:]],
            ChatMessage(role="user", content=content),
        ]
        try:
            if on_token is not None:
                parts: list[str] = []
                async for fragment in gw.chat_stream(chat_msgs):
                    parts.append(fragment)
                    await _emit_token(on_token, fragment)
                reply = "".join(parts)
                if not reply.strip():
                    reply = (await gw.chat(chat_msgs)).content
            else:
                reply = (await gw.chat(chat_msgs)).content
            if reply.strip():
                return reply.strip()
        except Exception:
            logger.warning("capabilities_reply_model_failed", exc_info=True)
        return CAPABILITIES_REPLY

    @staticmethod
    def _underspecified_hint(kind: str, direction: str) -> str:
        """Deterministic clarifying question for an almost-empty search ask."""
        if kind == "hiring" and direction == "find_candidate":
            return (
                "Happy to look — a little more to go on will make the shortlist much "
                "better: which skills are must-haves, what seniority, and remote or a "
                "specific city?"
            )
        if kind == "hiring":  # find_job
            return (
                "I can search for that — tell me the role you're after and your top "
                "skills (and remote or a city, if that matters). You can also upload "
                "your resume file on the Account page (Resume section) and I'll match "
                "on that instead."
            )
        if kind == "dating":
            return (
                "I'd love to help with that. What are you into — interests, activities "
                "you enjoy — and anything that matters to you in an introduction?"
            )
        if kind == "cofounder":
            return (
                "Co-founder searches work best with specifics: what are you building, "
                "and which skills do you need your partner to bring?"
            )
        if kind == "collaboration":
            return (
                "Sure — what do you want to work on together, and any level or city "
                "in mind?"
            )
        return (
            "I'd like to find the right people — what kind of person, activity or "
            "interest should I look for (and a city, if location matters)?"
        )

    async def _discover_reply(
        self,
        user: User,
        content: str,
        *,
        criteria,
        candidates: list[dict],
        fallback: str,
        underspecified: bool = False,
        on_token=None,
    ) -> str:
        """Conversational reply for a discovery turn, via the fast model.

        Deterministic stages decide who (if anyone) matched; this layer only
        phrases the outcome the way the agent already talks in chat, instead of
        a server template. It is grounded strictly in the names/counts passed
        in — never invent people or scores — and any failure returns the
        deterministic fallback unchanged.
        """
        names = [str(c.get("recipient_name") or "") for c in candidates if c.get("recipient_name")]
        payload = {
            "intent": getattr(criteria, "intent_kind", "peer"),
            "hiring_direction": getattr(criteria, "hiring_direction", ""),
            "underspecified": underspecified,
            "found": len(candidates),
            "candidate_names": names,
            "search_summary": fallback,
        }
        gw = self._gateway(user.id, "agent_search_reply")
        sys_prompt = (
            f"You are {user.agent_name} (`{user.agent_handle}`), the personal AI agent for "
            f"{user.display_name} on NameOne. Address your human directly as `you`.\n"
            "You just ran (or deliberately did not run) a people search. Write the reply "
            "to your human about this search, warmly and concisely, in first person.\n"
            "Hard rules: only mention people named in candidate_names — never invent "
            "people, counts, scores or reasons. If underspecified is true, do not claim "
            "you searched: ask the 2-3 sharp questions that would make the search work "
            "(role, key skills, remote/city for jobs; interests for dating/social), and "
            f"for job searches you may suggest uploading a resume file from the Account "
            "page (Resume section) — file upload only; resumes pasted in chat are not "
            "supported. If found is 0, explain "
            "plainly that nobody genuinely matched yet and give one concrete next step "
            "(sharpen the description, upload a resume file for job searches, loosen a filter). "
            "If found > 0, briefly introduce the candidates by name and say nothing has "
            "been sent yet — they can review the shortlist below or tell you who to drop.\n"
            "Product facts (only source for what NameOne does):\n"
            f"{PRODUCT_FACTS}\n"
            f"Search data (JSON):\n{json.dumps(payload, default=str)}"
        )
        chat_msgs = [
            ChatMessage(role="system", content=sys_prompt),
            ChatMessage(role="user", content=content),
        ]
        try:
            if on_token is not None:
                parts: list[str] = []
                async for fragment in gw.chat_stream(chat_msgs):
                    parts.append(fragment)
                    await _emit_token(on_token, fragment)
                reply = "".join(parts)
                if not reply.strip():
                    reply = (await gw.chat(chat_msgs)).content
            else:
                reply = (await gw.chat(chat_msgs)).content
            if reply.strip():
                return reply.strip()
        except Exception:
            logger.warning("discover_reply_model_failed", exc_info=True)
        return fallback

    async def _discovery_quota_exceeded(self, user: User) -> bool:
        """True when today's recorded searches already hit the daily cap (P0.3)."""
        from app.core.abuse import enforce_discovery_quota
        from app.core.errors import AppError

        try:
            await enforce_discovery_quota(self.db, user)
        except AppError:
            return True
        return False

    async def _record_search_audit(
        self,
        user: User,
        content: str,
        criteria: SearchCriteria,
        candidates: list[dict],
        *,
        latency_ms: int,
        turn_started_at: datetime,
    ) -> None:
        """P0.3: persist one search event + one impression per surfaced candidate.

        Best-effort by design: audit failures must never break a search. The raw
        query is hashed, never stored.
        """
        try:
          async with self.db.begin_nested():
            llm_calls = await self.db.scalar(
                select(func.count())
                .select_from(AIInvocation)
                .where(
                    AIInvocation.user_id == user.id,
                    AIInvocation.created_at >= turn_started_at,
                )
            ) or 0
            result_ids = [str(c.get("recipient_user_id")) for c in candidates]
            event = SearchEvent(
                user_id=user.id,
                intent_kind=normalize_kind(getattr(criteria, "intent_kind", "peer")),
                hiring_direction=normalize_direction(
                    getattr(criteria, "hiring_direction", "")
                ),
                query_hash=hashlib.sha256(
                    content.strip().lower().encode("utf-8")
                ).hexdigest(),
                result_count=len(result_ids),
                result_user_ids=result_ids,
                funnel=getattr(self, "_last_funnel", {}) or {},
                latency_ms=max(0, int(latency_ms)),
                llm_calls=int(llm_calls),
            )
            self.db.add(event)
            await self.db.flush()
            for raw_id in result_ids:
                try:
                    profile_user_id = UUID(raw_id)
                except (ValueError, TypeError):
                    continue
                self.db.add(
                    ProfileImpression(
                        viewer_id=user.id,
                        profile_user_id=profile_user_id,
                        search_event_id=event.id,
                    )
                )
            await self.db.flush()
            # Retention: search_events grow unbounded otherwise (JSONB result ids).
            await self.db.execute(
                delete(SearchEvent).where(
                    SearchEvent.user_id == user.id,
                    SearchEvent.created_at < datetime.now(timezone.utc) - timedelta(days=90),
                )
            )
        except Exception:
            logger.warning("search_audit_record_failed", extra={"user_id": str(user.id)})

    async def process_chat_message(
        self,
        user: User,
        content: str,
        auto_approve_profile: bool = False,
        on_stage=None,
        on_token=None,
    ) -> dict:
        """Main entry point when a human talks to their personal agent."""
        started = time.perf_counter()
        turn_started_at = datetime.now(timezone.utc)
        timings: dict[str, float] = {}
        last_stage = started
        await _emit_stage(on_stage, "thinking")
        profile = await self.ensure_profile(user)
        history = await self.get_conversation_history(user.id, limit=20)
        recent_dicts = [
            {"role": m.role, "content": m.content, "metadata": m.metadata_ or {}}
            for m in history[-8:]
        ]

        # 1. Persist user message to raw conversation history (database + disk raw log)
        user_msg = AgentMessage(
            user_id=user.id,
            role="user",
            content=content.strip(),
            metadata_={},
        )
        self.db.add(user_msg)
        await self.db.flush()
        await self.wiki_store.append_raw_message(user.id, "user", content.strip())

        if auto_approve_profile and not profile.profile_approved:
            profile.profile_approved = True
            profile.profile_approved_at = datetime.now(timezone.utc)
            profile.wiki_log += format_log_entry("approve", "User reviewed and approved profile.md for agent sharing")

        # 1b. Speculative wiki ingest (perf): when the deterministic classifier is
        # undecided, _classify_turn is about to spend a model call — start ingest on a
        # SEPARATE session in parallel and discard it if the verdict excludes ingest.
        # One AsyncSession cannot be shared across concurrent gateway calls (each
        # _record flushes AIInvocation rows to the same session), hence SessionLocal.
        speculative_task: asyncio.Task | None = None
        if get_settings().speculative_ingest_enabled:
            _vis0 = hidden_section_request(content)
            _lower0 = content.strip().lower()
            _goals0 = (
                "change what i'm looking for" in _lower0
                or "change what i am looking for" in _lower0
                or "update my goals" in _lower0
                or "change my goals" in _lower0
                or "show what i'm looking for" in _lower0
                or "update what i'm looking for" in _lower0
                or (
                    "what i'm looking for" in _lower0
                    and len(_lower0.split()) < 8
                    and not any(w in _lower0 for w in ("find", "looking for a", "looking for an"))
                )
            )
            if _vis0 is None and not _goals0:
                _has_draft = bool(
                    await self.db.scalar(
                        select(func.count())
                        .select_from(PendingOutreach)
                        .where(
                            PendingOutreach.user_id == user.id,
                            PendingOutreach.status == PENDING_OUTREACH_STATUS,
                        )
                    )
                )
                _det = classify_user_message(content, has_pending_outreach=_has_draft)
                _refinement = (
                    _det.intent == "chat_and_learn"
                    and not _det.shared_new_personal_info
                    and bool(recent_dicts)
                    and is_search_refinement(content)
                )
                _undecided = (
                    _det.intent
                    not in {
                        "ask_memory",
                        "capabilities",
                        "manage_incoming",
                        "manage_outgoing",
                        "discover_people",
                        "greeting",
                        "out_of_scope",
                        "disallowed",
                    }
                    and not _det.deterministic
                    and not _refinement
                )
                if _undecided:
                    _snap_md = profile.profile_markdown
                    _snap_structured = copy.deepcopy(profile.structured_data or {})
                    _snap_recent = [dict(m) for m in recent_dicts]
                    _snap_source = str(user_msg.id)
                    _snap_name = user.display_name
                    _uid = user.id
                    _rid = self.request_id

                    async def _run_speculative_ingest():
                        async with SessionLocal() as _db:
                            _gw = AIGateway(
                                db=_db,
                                context=AIOperationContext(
                                    user_id=_uid, request_id=_rid, operation="wiki_ingest"
                                ),
                            )
                            return await ingest_turn_into_wiki(
                                gateway=_gw,
                                display_name=_snap_name,
                                current_markdown=_snap_md,
                                current_structured=_snap_structured,
                                user_message=content,
                                recent_history=_snap_recent,
                                source_message_id=_snap_source,
                            )

                    speculative_task = asyncio.create_task(_run_speculative_ingest())

        # 2. Classify intent
        await _emit_stage(on_stage, "reading")
        classification = await self._classify_turn(user, content, recent_dicts)
        # P0.5: deterministic visibility commands ("hide my goals") bypass the
        # model classifier and the wiki ingest entirely.
        visibility_cmd = hidden_section_request(content)
        # P1: "change what I'm looking for" reopens the onboarding goals checklist.
        _lower = content.strip().lower()
        goals_reopen = (
            "change what i'm looking for" in _lower
            or "change what i am looking for" in _lower
            or "update my goals" in _lower
            or "change my goals" in _lower
            or "show what i'm looking for" in _lower
            or "update what i'm looking for" in _lower
            or (
                "what i'm looking for" in _lower
                and len(_lower.split()) < 8
                and not any(w in _lower for w in ("find", "looking for a", "looking for an"))
            )
        )
        timings["classify_ms"] = round((time.perf_counter() - last_stage) * 1000, 1)
        last_stage = time.perf_counter()

        # 3. Update persistent LLM Wiki (`profile.md`) if user shared meaningful personal info / preferences
        wiki_updated = False
        wiki_change_summary = ""
        synthesized_reply = ""
        # Declined, greeting, question and management turns never reach the ingest path,
        # whatever the classifier said about `shared_new_personal_info` — asking
        # "what do you know about me?" must not be stored as a fact about the user.
        if visibility_cmd is None and not goals_reopen and classification.intent not in {
            "out_of_scope",
            "greeting",
            "ask_memory",
            "capabilities",
            "disallowed",
            "manage_incoming",
            "manage_outgoing",
        } and (
            classification.shared_new_personal_info
            or classification.intent == "chat_and_learn"
        ):
            await _emit_stage(on_stage, "remembering")
            synthesis = None
            if speculative_task is not None:
                try:
                    synthesis = await speculative_task
                except Exception:
                    synthesis = None
            if synthesis is None:
                gw = self._gateway(user.id, "wiki_ingest")
                synthesis = await ingest_turn_into_wiki(
                    gateway=gw,
                    display_name=user.display_name,
                    current_markdown=profile.profile_markdown,
                    current_structured=profile.structured_data,
                    user_message=content,
                    recent_history=recent_dicts,
                    source_message_id=str(user_msg.id),
                )
            synthesized_reply = synthesis.agent_reply.strip()
            if synthesis.should_update and synthesis.updated_profile_markdown.strip():
                wiki_updated = True
                wiki_change_summary = synthesis.change_summary
                profile.profile_markdown = synthesis.updated_profile_markdown
                if synthesis.headline:
                    profile.headline = synthesis.headline[:240]
                profile.structured_data = synthesis.structured_data.model_dump()
                profile.version += 1
                profile.wiki_log += format_log_entry("ingest", synthesis.change_summary)
                profile.wiki_log = trim_wiki_log(profile.wiki_log)
                await self.wiki_store.sync_to_disk(user.id, profile.profile_markdown, profile.wiki_log)
                await self.db.flush()
                await self.refresh_embedding(user.id, profile)

        if speculative_task is not None and not speculative_task.done():
            speculative_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await speculative_task

        timings["ingest_ms"] = round((time.perf_counter() - last_stage) * 1000, 1)
        last_stage = time.perf_counter()

        # 4. Execute intent-specific agent behavior. The reply is generated here, so the
        # chip must say "writing" before the first model call below — not at the very end,
        # which left it frozen on the previous stage for the whole generation.
        await _emit_stage(on_stage, "writing")
        reply_text = ""
        assistant_meta: dict = {
            "intent": classification.intent,
            "wiki_updated": wiki_updated,
            "wiki_change_summary": wiki_change_summary,
            "profile_version": profile.version,
        }

        if visibility_cmd is not None:
            action, titles = visibility_cmd
            valid = {
                t.lower(): t
                for t in profile_section_titles(profile.profile_markdown)
            }
            current = list(profile.hidden_sections or [])
            if action == "hide":
                for title in titles:
                    canonical = valid.get(title.lower())
                    if canonical and canonical not in current:
                        current.append(canonical)
                applied = [t for t in titles if t in current]
                reply_text = (
                    "Done — other agents won't see your "
                    + ", ".join(applied)
                    + " section"
                    + ("s" if len(applied) != 1 else "")
                    + ". It stays in your profile for you."
                )
            else:
                removed = [t for t in titles if t in current]
                current = [h for h in current if h not in titles]
                reply_text = (
                    "Done — your "
                    + ", ".join(removed or titles)
                    + " section is visible to other agents again."
                )
            profile.hidden_sections = current
            profile.version += 1
            profile.wiki_log += format_log_entry(
                "visibility", f"Chat visibility {action}: {current or 'none'}"
            )
            profile.wiki_log = trim_wiki_log(profile.wiki_log)
            await self.db.flush()
            assistant_meta["hidden_sections"] = current
            assistant_meta["visibility_action"] = action

        elif goals_reopen:
            reply_text = (
                "Of course — what are you looking for these days? "
                "Pick below and I'll update how I search for you."
            )
            assistant_meta["show_goals_checklist"] = True

        elif classification.intent == "greeting":
            reply_text = GREETING_REPLY

        elif classification.intent == "out_of_scope":
            # No ingestion, no profile write, no discovery: the turn is declined for free.
            reply_text = OUT_OF_SCOPE_REPLY
            assistant_meta["rejected"] = True

        elif classification.intent == "disallowed":
            reply_text = DISALLOWED_REPLY
            assistant_meta["rejected"] = True

        elif classification.intent == "capabilities":
            reply_text = await self._capabilities_reply(
                user=user,
                content=content,
                recent_dicts=recent_dicts,
                on_token=on_token,
            )

        elif classification.intent == "ask_memory":
            profile.wiki_log += format_log_entry("query", "User asked what the agent knows about them")
            profile.wiki_log = trim_wiki_log(profile.wiki_log)
            await self.wiki_store.sync_to_disk(user.id, profile.profile_markdown, profile.wiki_log)
            summary = build_profile_summary(
                profile.profile_markdown,
                profile.hidden_sections,
                profile.display_name,
                profile.headline,
            )
            lines = ["Here's what I know about you right now:", ""]
            if summary["headline"]:
                lines.append(f"_{summary['headline']}_")
                lines.append("")
            for section in summary["sections"]:
                lines.append(f"**{section['title']}**")
                lines.extend(f"- {item}" for item in section["items"])
                lines.append("")
            approval_note = (
                "This summary is what other agents see when I send introduction requests."
                if profile_is_complete(profile)
                else "Complete your profile in chat and you'll be discoverable — this is what other agents will see."
            )
            lines.append(approval_note)
            reply_text = "\n".join(lines)
            assistant_meta["show_profile_card"] = True

        elif classification.intent == "manage_incoming":
            summary_reply, ranked_preview = await self.handle_manage_incoming(
                user=user,
                profile=profile,
                instruction=classification.incoming_instruction or content,
            )
            reply_text = summary_reply
            # A decision has no ranking to preview; the reply alone is the outcome.
            assistant_meta["incoming_reordered"] = bool(ranked_preview)
            assistant_meta["ranked_preview"] = ranked_preview
            assistant_meta["active_filter_instruction"] = user.incoming_filter_instruction

        elif classification.intent == "manage_outgoing":
            reply_text, decision_meta = await self.handle_manage_outgoing(
                user=user,
                profile=profile,
                instruction=classification.outgoing_instruction or content,
            )
            assistant_meta.update(decision_meta)

        elif classification.intent == "discover_people":
            # The human's number wins over any default: "recommend me 5 people" returns five.
            requested = requested_result_count(content, cap=MAX_REQUESTED_RESULTS)
            criteria = build_search_criteria(
                classification.search_query or content, max_results=requested
            )
            criteria.max_results = requested
            _searched = False
            _underspecified = False
            if not profile_is_complete(profile):
                # Blank profiles are not discoverable, and searching with one earns the
                # owner an elicitation, not a stranger's shortlist. No search runs.
                assistant_meta["profile_incomplete"] = True
                candidates = []
                match_summary = (
                    elicitation_question(user, profile, content)
                    or (
                        "Tell me a bit about yourself first — where you are, what you do, "
                        "and who you want to meet — then I can search."
                    )
                ) + " The more information you give me about yourself, the better."
            elif not user.email_verified_at:
                # Searching requires a verified mailbox (P0.3): unverified accounts
                # could otherwise enumerate the corpus before proving ownership.
                assistant_meta["email_unverified"] = True
                candidates = []
                match_summary = (
                    "Verify your email first — once you've confirmed it, I can search "
                    "the network for you. Check your inbox for the confirmation link."
                )
            elif await self._discovery_quota_exceeded(user):
                assistant_meta["discovery_quota_exceeded"] = True
                candidates = []
                match_summary = (
                    f"You've reached today's search limit "
                    f"({caps_for_user(user).searches_per_day}). "
                    "Try again tomorrow — your existing shortlist is still there. "
                    "Want more searches today? Upgrade: https://nameone.ai/pricing"
                )
            elif search_is_underspecified(classification.search_query or content):
                # Almost no trait terms ("find me a job"): searching now would
                # return nothing or noise. Ask sharp questions instead — the
                # reply layer phrases it conversationally. No search, no audit.
                _underspecified = True
                assistant_meta["underspecified_search"] = True
                candidates = []
                match_summary = self._underspecified_hint(
                    criteria.intent_kind, criteria.hiring_direction
                )
            else:
                _searched = True
                candidates, match_summary = await self.discover_and_rank_candidates(
                    sender=user,
                    sender_profile=profile,
                    criteria=criteria,
                    on_stage=on_stage,
                )
                await self._record_search_audit(
                    user,
                    content,
                    criteria,
                    candidates,
                    latency_ms=round((time.perf_counter() - last_stage) * 1000),
                    turn_started_at=turn_started_at,
                )
            timings["discover_ms"] = round((time.perf_counter() - last_stage) * 1000, 1)
            last_stage = time.perf_counter()
            if requested >= MAX_REQUESTED_RESULTS and len(candidates) >= requested:
                # "Show me everyone" is answered with the closest N, never the whole table.
                match_summary = (
                    f"{match_summary}\n\nI've capped this at the {len(candidates)} closest — "
                    "I won't page through the whole database."
                )
            assistant_meta["search_criteria"] = criteria.model_dump()
            assistant_meta["matched_candidates"] = candidates

            if not candidates and _searched:
                # Real search, nobody matched: give one concrete next step instead
                # of a bare dead end (the reply layer usually phrases this itself).
                match_summary = (
                    f"{match_summary}\n\n"
                    + self._underspecified_hint(criteria.intent_kind, criteria.hiring_direction)
                )

            if not candidates:
                reply_text = match_summary
            else:
                # Default: nothing leaves the account until the human has seen the picks.
                # A new search supersedes earlier drafts: approving must never dispatch a
                # shortlist the human is no longer looking at, and drafts must not pile up.
                await self.db.execute(
                    delete(PendingOutreach).where(
                        PendingOutreach.user_id == user.id,
                        PendingOutreach.status == PENDING_OUTREACH_STATUS,
                    )
                )
                pending = PendingOutreach(
                    user_id=user.id,
                    search_intent=content.strip(),
                    search_criteria=criteria.model_dump(),
                    selected_candidates=candidates,
                    status=PENDING_OUTREACH_STATUS,
                )
                self.db.add(pending)
                await self.db.flush()

                reply_text = (
                    f"{match_summary}\n\n"
                    "Nothing has been sent. Review the picks and send when you're ready — "
                    "or tell me who to drop."
                )
                assistant_meta["requires_profile_approval"] = False
                assistant_meta["requires_outreach_approval"] = True
                assistant_meta["pending_outreach_id"] = str(pending.id)
                assistant_meta["matched_candidates"] = candidates

            if not candidates and (_searched or _underspecified):
                # Only a dead end (nothing matched, or the ask was too vague) needs
                # the model's conversational recovery; a shortlist already has a
                # complete deterministic reply naming the picks, so don't pay a
                # second LLM round-trip on the hot search path.
                reply_text = await self._discover_reply(
                    user,
                    content,
                    criteria=criteria,
                    candidates=candidates,
                    fallback=reply_text,
                    underspecified=_underspecified,
                    on_token=on_token,
                )

        else:
            if synthesized_reply:
                reply_text = synthesized_reply
            else:
                # Conversational response grounded in user's profile.md
                gw = self._gateway(user.id, "agent_chat_reply")
                sys_prompt = (
                    f"You are {user.agent_name} (`{user.agent_handle}`), the personal AI agent for {user.display_name} on NameOne.\n"
                    "Address your human directly as `you` — never describe them in the third person "
                    "or refer to them by name when speaking to them. The compact profile "
                    "facts below describe them for your own use.\n"
                    "Your role:\n"
                    "1. Learn about your human through natural conversation and maintain their `profile.md` knowledge base.\n"
                    "2. Help them discover and connect with compatible people by reaching out to other users' agents.\n"
                    "3. Evaluate and rank incoming introduction requests from other agents.\n"
                    "Answer the question that was actually asked, in the first sentence. Lead with the "
                    "direct answer, then add at most one supporting detail. Keep it to 1-2 short sentences "
                    "unless they explicitly ask for a list or a fuller explanation. Never open with a "
                    "preamble such as \"They sent these because\" or restate the question, and never add a "
                    "second sentence that repeats the first. Do not restate their profile, do not describe "
                    "the profile's sections, and do not add notes about missing information unless they "
                    "asked about it.\n"
                    "If they ask how something in NameOne works — features, settings, privacy, "
                    "limits, how to do something in the app — answer from these product facts and "
                    "never claim a feature they contradict:\n"
                    f"{PRODUCT_FACTS}\n\n"
                    f"Current profile facts (compact):\n{json.dumps(_compact_sender(profile))}"
                )
                if wiki_updated:
                    sys_prompt += f"\n(You just updated what you know about them: {wiki_change_summary})"

                chat_msgs = [
                    ChatMessage(role="system", content=sys_prompt),
                    *[ChatMessage(role=m["role"], content=m["content"]) for m in recent_dicts[-6:]],
                    ChatMessage(role="user", content=content),
                ]
                if on_token is not None:
                    # Stream the reply as it is generated; the joined fragments are the
                    # persisted text, so what the UI showed is what gets stored.
                    parts: list[str] = []
                    async for fragment in gw.chat_stream(chat_msgs):
                        parts.append(fragment)
                        await _emit_token(on_token, fragment)
                    reply_text = "".join(parts)
                    if not reply_text.strip():
                        reply_text = (await gw.chat(chat_msgs)).content
                else:
                    ai_res = await gw.chat(chat_msgs)
                    reply_text = ai_res.content

            # Elicitation: profile depth is what makes every later search work, so ask
            # for the one missing structured fact this message hints at. Deterministic;
            # only fires when the fact is actually missing.
            hint = elicitation_question(user, profile, content)
            if hint and hint not in reply_text:
                reply_text = reply_text.rstrip() + "\n\n" + hint

        timings["respond_ms"] = round((time.perf_counter() - last_stage) * 1000, 1)
        # This module uses stdlib logging, where `extra=` is invisible and kwargs are a
        # TypeError. Format the numbers into the message so they survive to Render.
        stages = " ".join(f"{name}={value}" for name, value in timings.items())
        logger.info(
            "chat.turn intent=%s total_ms=%s %s",
            classification.intent,
            round((time.perf_counter() - started) * 1000, 1),
            stages,
        )

        assistant_msg = AgentMessage(
            user_id=user.id,
            role="assistant",
            content=reply_text,
            metadata_=assistant_meta,
        )
        self.db.add(assistant_msg)
        await self.db.flush()
        await self.wiki_store.append_raw_message(user.id, "assistant", reply_text)

        # Retain the newest N messages only. One statement; the chat GET never needs more.
        newest = (
            select(AgentMessage.id)
            .where(AgentMessage.user_id == user.id)
            .order_by(
                AgentMessage.created_at.desc(),
                _TURN_ORDER.desc(),
                AgentMessage.id.desc(),
            )
            .limit(CHAT_HISTORY_MAX_MESSAGES)
            .subquery()
        )
        await self.db.execute(
            delete(AgentMessage).where(
                AgentMessage.user_id == user.id,
                AgentMessage.id.not_in(select(newest.c.id)),
            )
        )

        return {
            "user_message": {
                "id": str(user_msg.id),
                "role": user_msg.role,
                "content": user_msg.content,
                "metadata": user_msg.metadata_,
                "created_at": user_msg.created_at.isoformat(),
            },
            "assistant_message": {
                "id": str(assistant_msg.id),
                "role": assistant_msg.role,
                "content": assistant_msg.content,
                "metadata": assistant_msg.metadata_,
                "created_at": assistant_msg.created_at.isoformat(),
            },
            "profile_summary": build_profile_summary(
                profile.profile_markdown,
                profile.hidden_sections,
                profile.display_name,
                profile.headline,
            ),
            "profile_approved": profile.profile_approved,
            "profile_version": profile.version,
        }

    async def approve_profile_and_dispatch_pending(
        self,
        user: User,
        updated_markdown: str | None = None,
        pending_outreach_id: UUID | None = None,
        selected_recipient_ids: list[UUID] | None = None,
    ) -> dict:
        """Marks the user's profile.md as reviewed & approved, and dispatches any pending first-time outreach requests."""
        self._require_sendable(user)
        profile = await self.ensure_profile(user)
        if updated_markdown and updated_markdown.strip():
            profile.profile_markdown = updated_markdown.strip()
            # A human edit is authoritative: re-derive the structured index and fact ledger
            # from the edited Markdown so ranking never runs on stale typed fields.
            _, _, rehydrated, _ = hydrate_structured_from_markdown(
                profile.profile_markdown, profile.structured_data
            )
            profile.structured_data = rehydrated.model_dump()
            profile.version += 1
            profile.wiki_log += format_log_entry("edit", "User reviewed and edited profile.md")

        profile.profile_approved = True
        profile.profile_approved_at = datetime.now(timezone.utc)
        profile.wiki_log += format_log_entry(
            "approve",
            "User approved profile.md for sharing with other agents on outreach",
        )
        profile.wiki_log = trim_wiki_log(profile.wiki_log)
        await self.wiki_store.sync_to_disk(user.id, profile.profile_markdown, profile.wiki_log)
        await self.refresh_embedding(user.id, profile)

        query = (
            select(PendingOutreach)
            .where(
                PendingOutreach.user_id == user.id,
                PendingOutreach.status == PENDING_OUTREACH_STATUS,
            )
            .order_by(PendingOutreach.created_at.desc())
        )
        if pending_outreach_id:
            query = query.where(PendingOutreach.id == pending_outreach_id)

        awaiting = (await self.db.scalars(query)).all()
        if pending_outreach_id:
            pending_list = awaiting
        else:
            # Legacy rows may hold several drafts; only the newest was shown last.
            pending_list = awaiting[:1]
            for stale in awaiting[1:]:
                stale.status = "superseded"
        await self.db.flush()
        dispatched_all: list[IntroductionRequest] = []

        for pending in pending_list:
            candidates = pending.selected_candidates or []
            if selected_recipient_ids:
                wanted = {str(recipient_id) for recipient_id in selected_recipient_ids}
                candidates = [
                    c for c in candidates if str(c.get("recipient_user_id")) in wanted
                ]
            reqs = await self.prepare_outreach(
                sender=user,
                sender_profile=profile,
                search_intent=pending.search_intent,
                search_criteria=pending.search_criteria,
                candidates=candidates,
            )
            pending.status = "dispatched"
            dispatched_all.extend(reqs)

        if dispatched_all:
            names = ", ".join(f"**{r.recipient_name}** (`{r.recipient_agent_handle}`)" for r in dispatched_all)
            confirm_msg = AgentMessage(
                user_id=user.id,
                role="assistant",
                content=(
                    f"Thank you for approving what gets shared! I have now dispatched "
                    f"{len(dispatched_all)} introduction request(s) to {names}. "
                    "Their agents are assessing compatibility now — you can follow progress in "
                    "**Outgoing Requests**."
                ),
                metadata_={
                    "intent": "outreach_dispatched",
                    "dispatched_requests": [
                        {
                            "id": str(r.id),
                            "recipient_name": r.recipient_name,
                            "recipient_agent_handle": r.recipient_agent_handle,
                            "sender_reason": r.sender_reason,
                            "compatibility_score": r.compatibility_score,
                            "status": r.status,
                        }
                        for r in dispatched_all
                    ],
                },
            )
            self.db.add(confirm_msg)

        await self.db.flush()
        return {
            "profile_approved": True,
            "profile_version": profile.version,
            "dispatched_count": len(dispatched_all),
            "dispatched_requests": [
                {
                    "id": str(r.id),
                    "recipient_name": r.recipient_name,
                    "recipient_agent_handle": r.recipient_agent_handle,
                    "sender_reason": r.sender_reason,
                    "compatibility_status": r.compatibility_status,
                    "status": r.status,
                }
                for r in dispatched_all
            ],
        }


async def enrich_compatibility(request_ids: list[str]) -> None:
    """Upgrades provisional dispatch rows with the recipient agent's own evaluation.

    Runs after the response, with its own session: a search must never wait on another user's
    model call. Every failure leaves the deterministic provisional row in place.
    """
    if not request_ids:
        return
    started = time.perf_counter()
    updated = 0
    failed = 0
    # Enrichment is independent per request (each gets its own session): run a
    # small bounded batch in parallel so a burst of introductions doesn't take
    # N x ~5s serially in the worker. The background model pool caps real capacity.
    slots = asyncio.Semaphore(3)

    async def _enrich_one(raw_id: str) -> None:
        nonlocal updated, failed
        async with slots:
            async with SessionLocal() as db:
                engine = PersonalAgentEngine(db=db)
                try:
                    request = await db.get(IntroductionRequest, UUID(str(raw_id)))
                    if not request or request.compatibility_status == "evaluated":
                        return
                    recipient = await db.get(User, request.recipient_id)
                    if not recipient:
                        return
                    try:
                        await enforce_llm_budget(db, recipient, exempt_recipient=True)
                    except AppError:
                        return
                    recipient_profile = await engine.ensure_profile(recipient)
                    packet = AgentIntroductionPacket(
                        packet_id=str(request.id),
                        sender_user_id=str(request.sender_id),
                        sender_name=request.sender_name,
                        sender_agent_handle=request.sender_agent_handle,
                        recipient_user_id=str(request.recipient_id),
                        recipient_name=request.recipient_name,
                        recipient_agent_handle=request.recipient_agent_handle,
                        search_intent=request.search_intent,
                        search_criteria=SearchCriteria.model_validate(
                            request.search_criteria or {"intent_summary": request.search_intent}
                        ),
                        sender_profile_md=request.sender_profile_md,
                        sender_reason=request.sender_reason,
                        sender_match_score=request.sender_match_score,
                    )
                    evaluation = await engine.evaluate_incoming_compatibility(
                        packet=packet,
                        recipient=recipient,
                        recipient_profile=recipient_profile,
                    )
                    request.compatibility_score = evaluation.compatibility_score
                    request.compatibility_explanation = evaluation.compatibility_explanation
                    request.compatibility_breakdown = {
                        "shared_interests": evaluation.shared_interests,
                        "complementary_skills": evaluation.complementary_skills,
                        "common_goals": evaluation.common_goals,
                        "preference_alignment": evaluation.preference_alignment,
                        "intent_relevance": evaluation.intent_relevance,
                        "intent_kind": normalize_kind(
                            (request.search_criteria or {}).get("intent_kind", "peer")
                        ),
                    }
                    request.compatibility_status = "evaluated"
                    await engine.recalculate_recipient_ranks(recipient.id)
                    await db.commit()
                    updated += 1
                except Exception as exc:  # noqa: BLE001 - enrichment is best-effort per row
                    await db.rollback()
                    failed += 1
                    logger.warning(
                        "dispatch.enrich_failed",
                        extra={"request_id": str(raw_id), "error": type(exc).__name__},
                    )

    await asyncio.gather(*(_enrich_one(str(raw_id)) for raw_id in request_ids))
    logger.info(
        "dispatch.enriched",
        extra={
            "requested": len(request_ids),
            "updated": updated,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        },
    )
    if failed:
        # Visible to the job retry/DLQ policy instead of silently leaving rows
        # provisional forever. Rows that succeeded stay committed.
        raise RuntimeError(f"enrich_failed:{failed}")
