from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import TypedDict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID


CaptureStatus = Literal["pending", "active", "stopped", "expired", "failed"]
ConsentStatus = Literal["pending", "approved", "declined"]
AgentType = Literal["root_agent", "subagent", "unclassified"]
TelemetrySignal = Literal["log", "trace", "metric"]

class AgentCreate(BaseModel):
    name: str
    description: str
    framework: str

class AgentUpdate(TypedDict, total=False):
    name: str
    description: str
    framework: str

class AgentResponse(AgentCreate):
    agent_id : UUID
    created_at : datetime
    last_seen_at: datetime| None = None
    model_config = ConfigDict(from_attributes=True)


class CaptureSessionCreate(BaseModel):
    root_thread_id: str
    expires_in_seconds: int = Field(default=1800, ge=1)


class CaptureConsentIn(BaseModel):
    consent_status: Literal["approved", "declined"]


class CaptureSessionStopIn(BaseModel):
    reason: str | None = None


class CaptureSessionResponse(BaseModel):
    session_id: UUID
    root_thread_id: str
    status: CaptureStatus
    consent_status: ConsentStatus
    created_at: datetime
    started_at: datetime | None = None
    expires_at: datetime
    stopped_at: datetime | None = None
    failure_reason: str | None = None
    stop_reason: str | None = None
    model_config = ConfigDict(from_attributes=True)


class TelemetryThreadEdgeIn(BaseModel):
    edge_id: UUID | None = None
    child_thread_id: str
    parent_thread_id: str
    source_event: str = "agent.spawn.upsert_thread_spawn_edge"
    observed_at: datetime | None = None


class TelemetryUsageRecordIn(BaseModel):
    dedupe_key: str
    source_signal: TelemetrySignal
    source_event_name: str
    metric_name: str | None = None
    operation_name: str | None = None
    success: bool | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    conversation_id: str
    turn_id: str | None = None
    model: str | None = None
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    tool_tokens: int = Field(default=0, ge=0)
    estimated_usd: Decimal | None = Field(default=None, ge=0)
    observed_at: datetime | None = None


class TelemetryDiagnosticEventIn(BaseModel):
    source_signal: TelemetrySignal
    event_name: str
    conversation_id: str | None = None
    turn_id: str | None = None
    payload: dict
    ttl_seconds: int = Field(default=900, ge=1)

    def expires_at(self) -> datetime:
        return datetime.now(timezone.utc) + timedelta(seconds=self.ttl_seconds)


class TelemetryBatchIn(BaseModel):
    capture_session_id: UUID | None = None
    root_thread_id: str | None = None
    thread_edges: list[TelemetryThreadEdgeIn] = Field(default_factory=list)
    usage_records: list[TelemetryUsageRecordIn] = Field(default_factory=list)
    diagnostic_events: list[TelemetryDiagnosticEventIn] = Field(default_factory=list)


class TelemetryIngestResponse(BaseModel):
    capture_session_id: UUID | None = None
    thread_edges_upserted: int
    usage_records_inserted: int
    usage_records_deduplicated: int
    diagnostic_events_inserted: int
    diagnostic_events_purged: int
