from datetime import datetime
from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, Field
from app.domain.types import FactSource, Visibility

class EvidenceFact(BaseModel):
    id: UUID | None = None
    key: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=1000)
    category: str = Field(max_length=60)
    source_type: FactSource
    source_ref: str | None = None
    confidence: float = Field(ge=0, le=1)
    visibility: Visibility = Visibility.PRIVATE
    last_confirmed_at: datetime | None = None

class Capability(BaseModel):
    name: str
    level: Literal["learning", "working", "advanced", "expert"] = "working"
    years: float | None = Field(default=None, ge=0, le=80)
    evidence_fact_ids: list[UUID] = []

class Availability(BaseModel):
    status: Literal["available", "limited", "unavailable", "unknown"] = "unknown"
    from_date: datetime | None = None
    hours_per_week: int | None = Field(default=None, ge=0, le=168)

class PersonModelV1(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    summary: str = ""
    professional: dict[str, Any] = {}
    capabilities: list[Capability] = []
    interests: list[str] = []
    goals: list[str] = []
    preferences: list[str] = []
    availability: Availability = Availability()
    social_preferences: dict[str, Any] = {}
    relationship_preferences: dict[str, Any] = {}
    communication_style: dict[str, Any] = {}
    current_objectives: list[str] = []
    experience_signals: list[str] = []
    confidence: dict[str, float] = {}

class PublicProjection(BaseModel):
    user_id: UUID
    projection_type: Visibility
    display_name: str
    headline: str
    bio: str | None = None
    approximate_location: str | None = None
    capabilities: list[str] = []
    interests: list[str] = []
    availability: str | None = None
    verification_level: str
