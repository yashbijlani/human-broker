from typing import Literal
from pydantic import BaseModel, Field


class ProfileFact(BaseModel):
    # Defaults keep model output lenient: the authoritative ledger is always re-derived from
    # the rendered Markdown, so malformed model-supplied facts can never fail validation.
    id: str = ""
    category: Literal[
        "skills",
        "interests",
        "goals",
        "personality",
        "preferences",
        "looking_for",
    ] = "skills"
    text: str = ""
    source_message_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    status: Literal["active", "superseded"] = "active"
    superseded_by: str | None = None


class ProfileStructuredData(BaseModel):
    interests: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    goals: list[str] = Field(default_factory=list)
    personality: list[str] = Field(default_factory=list)
    preferences: list[str] = Field(default_factory=list)
    looking_for: list[str] = Field(default_factory=list)
    location: str = ""
    domains: list[str] = Field(default_factory=list)
    facts: list[ProfileFact] = Field(default_factory=list)


class AgentIntentClassification(BaseModel):
    # The agent has exactly two jobs: learn who its human is, and match them with people.
    # `out_of_scope` is the gate that keeps everything else out cheaply (no ingestion, no
    # profile write); `greeting` gets a canned onboarding reply with no model call at all.
    intent: Literal[
        "chat_and_learn",
        "ask_memory",
        "capabilities",
        "discover_people",
        "manage_incoming",
        "manage_outgoing",
        "greeting",
        "out_of_scope",
        "disallowed",
    ] = "chat_and_learn"
    shared_new_personal_info: bool = False
    # Deterministic guards (memory probes, intros, negations) set this: the engine treats
    # the label as authoritative instead of letting the model classifier override it.
    deterministic: bool = False
    search_query: str | None = None
    incoming_instruction: str | None = None
    outgoing_instruction: str | None = None


class OutgoingDraftSelection(BaseModel):
    """Which candidates in the current draft match a filter instruction."""

    matching_candidate_ids: list[str] = Field(default_factory=list)


class WikiSynthesisResult(BaseModel):
    should_update: bool = True
    change_summary: str = "Updated profile knowledge base"
    headline: str = ""
    updated_profile_markdown: str
    structured_data: ProfileStructuredData = Field(default_factory=ProfileStructuredData)
    agent_reply: str = Field(default="", max_length=12000)


class ProfilePatchOperation(BaseModel):
    section: Literal["skills", "interests", "goals", "personality", "preferences", "looking_for"]
    op: Literal["add", "replace", "remove"]
    text: str = Field(default="", max_length=300)
    match: str = Field(default="", max_length=300)


class WikiPatchResult(BaseModel):
    """A small edit to `profile.md` instead of a full rewrite.

    Ingest is the slowest model call in a personal-update turn mainly because the model
    re-emits the whole document (~1,500 tokens out). A patch — a few bullet operations —
    is ~200 tokens out; the server rebuilds the document deterministically. Anything
    structural still goes through `needs_full_rewrite` and the full synthesis path.
    """

    should_update: bool = True
    change_summary: str = ""
    headline: str | None = None
    summary: str | None = Field(default=None, max_length=1200)
    operations: list[ProfilePatchOperation] = Field(default_factory=list, max_length=8)
    agent_reply: str = Field(default="", max_length=12000)
    needs_full_rewrite: bool = False


class SearchCriteria(BaseModel):
    intent_summary: str = Field(max_length=600)
    keywords: list[str] = Field(default_factory=list, max_length=20)
    desired_skills: list[str] = Field(default_factory=list, max_length=20)
    desired_interests: list[str] = Field(default_factory=list, max_length=20)
    desired_goals: list[str] = Field(default_factory=list, max_length=20)
    preferences: list[str] = Field(default_factory=list, max_length=20)
    max_results: int = 5
    # Search-intent taxonomy (agent/intents.py). Peer is the default and the fallback for
    # anything unclassified, so older stored criteria keep working unchanged.
    intent_kind: str = Field(default="peer", max_length=24)
    hiring_direction: str = Field(default="", max_length=24)
    # QueryPlan hard filters (deterministic parse; unknown candidate values pass).
    location: str = Field(default="", max_length=80)
    remote: str = Field(default="", max_length=16)
    seniority: str = Field(default="", max_length=32)
    min_years: int | None = None
    availability: str = Field(default="", max_length=32)
    must_skills: list[str] = Field(default_factory=list, max_length=20)


class SenderCandidateMatch(BaseModel):
    candidate_user_id: str
    match_score: int = Field(ge=0, le=100, default=82)
    should_request_intro: bool = True
    # A reason is a sentence, not an essay: output length is most of this call's latency.
    sender_reason: str = Field(max_length=400)


class SenderEvaluationBatch(BaseModel):
    selected_matches: list[SenderCandidateMatch] = Field(default_factory=list, max_length=20)
    agent_summary_to_user: str = Field(default="", max_length=280)


class CompatibilityEvaluation(BaseModel):
    compatibility_score: int = Field(ge=0, le=100, default=80)
    compatibility_explanation: str = Field(max_length=1200)
    shared_interests: list[str] = Field(default_factory=list, max_length=12)
    complementary_skills: list[str] = Field(default_factory=list, max_length=12)
    common_goals: list[str] = Field(default_factory=list, max_length=12)
    preference_alignment: str = Field(default="", max_length=600)
    intent_relevance: str = Field(default="", max_length=600)


class IncomingRerankItem(BaseModel):
    request_id: str
    new_rank: int
    matches_preference: bool = True
    custom_note: str = Field(max_length=600)


class IncomingRerankResult(BaseModel):
    summary_response: str = Field(
        description=(
            "Direct answer in 1–2 short sentences: first sentence answers why / what changed, "
            "then at most one fact. No preamble, no restating the question, no profile recaps."
        )
    )
    active_filter_label: str
    ranked_items: list[IncomingRerankItem] = Field(default_factory=list, max_length=200)


class IncomingDecisionSelection(BaseModel):
    matching_request_ids: list[str] = Field(
        default_factory=list,
        max_length=200,
        description=(
            "IDs of the pending requests whose sender matches the criterion. Empty if none do."
        ),
    )


class AgentIntroductionPacket(BaseModel):
    protocol_version: str = "human-broker-a2a/1.0"
    packet_id: str
    sender_user_id: str
    sender_name: str
    sender_agent_handle: str
    recipient_user_id: str
    recipient_name: str
    recipient_agent_handle: str
    search_intent: str
    search_criteria: SearchCriteria
    sender_profile_md: str
    sender_reason: str
    sender_match_score: int
