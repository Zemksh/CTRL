import uuid
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column
from .database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Agent(Base):
    __tablename__ = "agents"

    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4
    )

    name: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(String)
    framework: Mapped[str] = mapped_column(String)

    created_at : Mapped[datetime] = mapped_column(
        DateTime,
        default=utc_now
    )

    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True
    )


class TelemetryThreadEdge(Base):
    """The normalized child -> parent thread relationship from Codex."""

    __tablename__ = "telemetry_thread_edges"
    __table_args__ = (
        UniqueConstraint(
            "capture_session_id",
            "child_thread_id",
            name="uq_thread_edge_session_child",
        ),
    )

    edge_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    child_thread_id: Mapped[str] = mapped_column(String(128), index=True)
    parent_thread_id: Mapped[str] = mapped_column(String(128), index=True)
    source_event: Mapped[str] = mapped_column(
        String(128), default="agent.spawn.upsert_thread_spawn_edge"
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)
    capture_session_id: Mapped[uuid.UUID | None] = mapped_column(Uuid,ForeignKey("telemetry_capture_sessions.session_id"),index=True,nullable=True,)


class TelemetryUsageRecord(Base):
    """Compact, deduplicated usage observations used for later cost reconciliation.

    A logical turn may produce an API event, a turn-cost event, and one or more
    token metrics. ``logical_turn_key`` groups those observations while
    ``dedupe_key`` prevents the same observation from being inserted twice.
    ``is_canonical`` is deliberately explicit so spend calculation does not
    accidentally sum every source independently.
    """

    __tablename__ = "telemetry_usage_records"
    __table_args__ = (
        UniqueConstraint(
            "capture_session_id",
            "dedupe_key",
            name="uq_usage_session_dedupe",
        ),
    )

    usage_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    dedupe_key: Mapped[str] = mapped_column(String(256), index=True)
    logical_turn_key: Mapped[str] = mapped_column(String(300), index=True)
    source_signal: Mapped[str] = mapped_column(String(16))
    source_event_name: Mapped[str] = mapped_column(String(128))
    metric_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    operation_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    success: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    conversation_id: Mapped[str] = mapped_column(String(128), index=True)
    turn_id: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    root_thread_id: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    agent_type: Mapped[str] = mapped_column(String(32), index=True)
    model: Mapped[str | None] = mapped_column(String(160), nullable=True)

    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(Integer, default=0)
    tool_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)

    is_canonical: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    capture_session_id: Mapped[uuid.UUID | None] = mapped_column(Uuid,ForeignKey("telemetry_capture_sessions.session_id"),index=True,nullable=True,)


class TelemetryDiagnosticEvent(Base):
    """Short-lived raw event capture used only for correlation/debugging."""

    __tablename__ = "telemetry_diagnostic_events"

    diagnostic_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    source_signal: Mapped[str] = mapped_column(String(16))
    event_name: Mapped[str] = mapped_column(String(160), index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    turn_id: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    payload_json: Mapped[str] = mapped_column(Text)
    capture_session_id: Mapped[uuid.UUID | None] = mapped_column(Uuid,ForeignKey("telemetry_capture_sessions.session_id"),index=True,nullable=True,)

class CaptureSession(Base):

    __tablename__ = "telemetry_capture_sessions"
    session_id : Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    root_thread_id : Mapped[str] = mapped_column(String(128),index= True)
    status : Mapped[str] = mapped_column(String(16),default="pending",index=True)
    consent_status: Mapped[str] = mapped_column(String(16),default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    started_at: Mapped[datetime|None] = mapped_column(DateTime,index=True,nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    stopped_at: Mapped[datetime|None] = mapped_column(DateTime, index=True,nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stop_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

