from typing import Literal
from pydantic import BaseModel, Field


class ProfileStructuredData(BaseModel):
    interests: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    goals: list[str] = Field(default_factory=list)
    personality: list[str] = Field(default_factory=list)
    preferences: list[str] = Field(default_factory=list)
    looking_for: list[str] = Field(default_factory=list)


class AgentIntentClassification(BaseModel):
    intent: Literal["chat_and_learn", "ask_memory", "discover_people", "manage_incoming"] = "chat_and_learn"
    shared_new_personal_info: bool = False
    search_query: str | None = None
    incoming_instruction: str | None = None


class WikiSynthesisResult(BaseModel):
    should_update: bool = True
    change_summary: str = "Updated profile knowledge base"
    headline: str = ""
    updated_profile_markdown: str
    structured_data: ProfileStructuredData = Field(default_factory=ProfileStructuredData)
    agent_reply: str = ""


class SearchCriteria(BaseModel):
    intent_summary: str
    keywords: list[str] = Field(default_factory=list)
    desired_skills: list[str] = Field(default_factory=list)
    desired_interests: list[str] = Field(default_factory=list)
    desired_goals: list[str] = Field(default_factory=list)
    preferences: list[str] = Field(default_factory=list)
    max_results: int = 3


class SenderCandidateMatch(BaseModel):
    candidate_user_id: str
    match_score: int = Field(ge=0, le=100, default=82)
    should_request_intro: bool = True
    sender_reason: str


class SenderEvaluationBatch(BaseModel):
    selected_matches: list[SenderCandidateMatch] = Field(default_factory=list)
    agent_summary_to_user: str


class CompatibilityEvaluation(BaseModel):
    compatibility_score: int = Field(ge=0, le=100, default=80)
    compatibility_explanation: str
    shared_interests: list[str] = Field(default_factory=list)
    complementary_skills: list[str] = Field(default_factory=list)
    common_goals: list[str] = Field(default_factory=list)
    preference_alignment: str = ""
    intent_relevance: str = ""


class IncomingRerankItem(BaseModel):
    request_id: str
    new_rank: int
    matches_preference: bool = True
    custom_note: str


class IncomingRerankResult(BaseModel):
    summary_response: str
    active_filter_label: str
    ranked_items: list[IncomingRerankItem] = Field(default_factory=list)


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
