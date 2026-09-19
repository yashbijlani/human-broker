from uuid import UUID
from pydantic import BaseModel, Field
from app.domain.types import IntentType

class SearchIntent(BaseModel):
    intent_type: IntentType = IntentType.EXPERTISE
    target_person_types: list[str] = []
    purpose: str = Field(min_length=1, max_length=1000)
    required_capabilities: list[str] = []
    preferred_capabilities: list[str] = []
    location: str | None = None
    max_distance_km: float | None = Field(default=None, gt=0, le=10000)
    budget_max: float | None = Field(default=None, ge=0)
    availability: str | None = None
    relationship_type: str | None = None
    urgency: str | None = None
    constraints: list[str] = []
    exclusions: list[str] = []
    prefer_mutuals: bool = False

class MatchEvidence(BaseModel):
    fact_id: UUID
    claim: str
    relevance: str
    source_type: str

class CandidateResult(BaseModel):
    user_id: UUID
    display_name: str
    headline: str
    approximate_location: str | None = None
    relevant_attributes: list[str] = []
    evidence: list[MatchEvidence]
    reasons: list[str]
    can_request_introduction: bool
    internal_score: float = Field(exclude=True)

class SearchRequest(BaseModel):
    query: str = Field(min_length=3, max_length=2000)
    session_id: UUID | None = None
    limit: int = Field(default=5, ge=1, le=20)

class SearchResponse(BaseModel):
    session_id: UUID
    intent: SearchIntent
    results: list[CandidateResult]
    suggestions: list[str]
