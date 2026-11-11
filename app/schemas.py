from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from .models import MeetingStatus, DecisionStatus

class MeetingCreate(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    agenda: str = Field(min_length=10)
    founder_context: str = ""

class ContributionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    role: str
    phase: str
    assessment: str
    critique: str
    model_provider: str
    model_name: str

class ResolutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    recommendation: str
    rationale: str
    dissent_and_open_questions: str
    decision_status: DecisionStatus
    founder_notes: str

class MeetingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    agenda: str
    founder_context: str
    status: MeetingStatus
    created_at: datetime
    completed_at: datetime | None
    contributions: list[ContributionOut] = []
    resolution: ResolutionOut | None = None

class MeetingRunEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    attempt: int
    event_type: str
    phase: str
    role: str | None
    message: str
    created_at: datetime

class MeetingProgressOut(BaseModel):
    meeting: MeetingOut
    events: list[MeetingRunEventOut]

class DecisionCreate(BaseModel):
    action: str = Field(pattern="^(approve|reject|revise|defer)$")
    comments: str = ""
    actor: str = "Founder"

class ExecutiveOut(BaseModel):
    role: str
    title: str
    mandate: str
