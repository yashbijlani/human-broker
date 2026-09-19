from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.search import CandidateResult, SearchIntent


class BrokerState(BaseModel):
    active_intent: SearchIntent | None = None
    active_search_session_id: UUID | None = None
    retrieved_candidates: list[UUID] = []
    retrieved_conversations: list[UUID] = []
    selected_candidates: list[UUID] = []
    current_context: Literal["people", "messages", "profile", "memory", "connections", "general"] = "general"
    active_conversation_id: UUID | None = None


class BrokerPlan(BaseModel):
    action: Literal[
        "search_people",
        "get_person_profile",
        "explain_candidate",
        "check_introduction_eligibility",
        "request_introduction",
        "get_my_profile",
        "get_my_memory",
        "list_connections",
        "list_introductions",
        "search_messages",
        "get_conversation",
        "summarize_conversation",
        "draft_reply",
        "update_my_memory",
        "deny_private_request",
        "clarify",
    ]
    search_intent: SearchIntent | None = None
    candidate_number: int | None = Field(default=None, ge=1, le=20)
    conversation_id: UUID | None = None
    conversation_number: int | None = Field(default=None, ge=1, le=50)
    memory_content: str | None = Field(default=None, max_length=1000)
    draft_instruction: str | None = Field(default=None, max_length=500)
    clarification: str | None = Field(default=None, max_length=500)


class ToolTrace(BaseModel):
    tool: str
    arguments: dict[str, Any] = {}
    status: Literal["success", "denied", "error"]
    duration_ms: int
    summary: str


class PersonCardPayload(BaseModel):
    type: Literal["people"] = "people"
    people: list[CandidateResult]


class IntroductionCardPayload(BaseModel):
    type: Literal["introduction"] = "introduction"
    introduction_id: UUID
    target_name: str
    status: str
    reason: str
    proposed_message: str
    shared: list[str]
    not_shared: list[str]


class MessageCard(BaseModel):
    conversation_id: UUID
    participant_name: str
    preview: str
    category: str
    reason: str
    score: float
    needs_response: bool


class MessageListPayload(BaseModel):
    type: Literal["messages"] = "messages"
    messages: list[MessageCard]


class MemoryCard(BaseModel):
    id: UUID
    content: str
    memory_type: str
    source: str
    confidence: float
    visibility: str
    status: str


class MemoryPayload(BaseModel):
    type: Literal["memory"] = "memory"
    memories: list[MemoryCard]


class MemoryProposalPayload(BaseModel):
    type: Literal["memory_proposal"] = "memory_proposal"
    memory: MemoryCard


class ProfilePayload(BaseModel):
    type: Literal["profile"] = "profile"
    profile: dict[str, Any]
    sections: dict[str, Any]


class ConversationPayload(BaseModel):
    type: Literal["conversation"] = "conversation"
    conversation_id: UUID
    participant_name: str
    messages: list[dict[str, Any]]
    summary: str | None = None
    draft: str | None = None


BrokerPayload = (
    PersonCardPayload
    | IntroductionCardPayload
    | MessageListPayload
    | MemoryPayload
    | MemoryProposalPayload
    | ProfilePayload
    | ConversationPayload
)


class BrokerMessageRequest(BaseModel):
    message: str = Field(min_length=2, max_length=4000)
    session_id: UUID | None = None


class BrokerMessageResponse(BaseModel):
    session_id: UUID
    message: str
    action: str
    payload: BrokerPayload | None = None
    suggestions: list[str] = []
    state: BrokerState
    traces: list[ToolTrace] = []
