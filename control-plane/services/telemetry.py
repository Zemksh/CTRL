import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..models import TelemetryDiagnosticEvent, TelemetryThreadEdge, TelemetryUsageRecord
from ..schemas import TelemetryBatchIn


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _classify_agent_type(
    conversation_id: str,
    root_thread_id: str | None,
    child_thread_ids: set[str],
) -> str:
    if conversation_id in child_thread_ids:
        return "subagent"
    if root_thread_id and conversation_id == root_thread_id:
        return "root_agent"
    return "unclassified"


def ingest_telemetry(db: Session, batch: TelemetryBatchIn) -> dict[str, int]:
    now = _utc_now()
    purged = db.execute(
        delete(TelemetryDiagnosticEvent).where(TelemetryDiagnosticEvent.expires_at <= now)
    ).rowcount or 0

    for edge in batch.thread_edges:
        existing = db.scalar(
            select(TelemetryThreadEdge).where(
                TelemetryThreadEdge.child_thread_id == edge.child_thread_id,
                TelemetryThreadEdge.capture_session_id == batch.capture_session_id,
            )
        )
        if existing is None:
            existing = TelemetryThreadEdge(
                edge_id=edge.edge_id or uuid.uuid4(),
                child_thread_id=edge.child_thread_id,
                capture_session_id=batch.capture_session_id,
            )
            db.add(existing)
        existing.parent_thread_id = edge.parent_thread_id
        existing.source_event = edge.source_event
        existing.observed_at = edge.observed_at or now
        existing.updated_at = now

    db.flush()
    child_thread_ids = set(
        db.scalars(
            select(TelemetryThreadEdge.child_thread_id).where(
                TelemetryThreadEdge.capture_session_id == batch.capture_session_id
            )
        ).all()
    )

    # Edges and usage can arrive in either order. Reclassify observations that
    # were stored before their child-thread edge was known.
    if child_thread_ids:
        db.execute(
            update(TelemetryUsageRecord)
            .where(
                TelemetryUsageRecord.conversation_id.in_(child_thread_ids),
                TelemetryUsageRecord.capture_session_id == batch.capture_session_id,
            )
            .values(agent_type="subagent")
        )
    if batch.root_thread_id:
        db.execute(
            update(TelemetryUsageRecord)
            .where(
                TelemetryUsageRecord.conversation_id == batch.root_thread_id,
                TelemetryUsageRecord.capture_session_id == batch.capture_session_id,
            )
            .values(root_thread_id=batch.root_thread_id, agent_type="root_agent")
        )

    inserted = 0
    deduplicated = 0
    for record in batch.usage_records:
        existing = db.scalar(
            select(TelemetryUsageRecord).where(
                TelemetryUsageRecord.dedupe_key == record.dedupe_key,
                TelemetryUsageRecord.capture_session_id == batch.capture_session_id,
            )
        )
        if existing is not None:
            deduplicated += 1
            continue

        turn_key = f"{record.conversation_id}:{record.turn_id or 'no-turn'}"
        db.add(
            TelemetryUsageRecord(
                dedupe_key=record.dedupe_key,
                logical_turn_key=turn_key,
                source_signal=record.source_signal,
                source_event_name=record.source_event_name,
                metric_name=record.metric_name,
                operation_name=record.operation_name,
                success=record.success,
                duration_ms=record.duration_ms,
                conversation_id=record.conversation_id,
                turn_id=record.turn_id,
                capture_session_id=batch.capture_session_id,
                root_thread_id=batch.root_thread_id,
                agent_type=_classify_agent_type(
                    record.conversation_id, batch.root_thread_id, child_thread_ids
                ),
                model=record.model,
                input_tokens=record.input_tokens,
                output_tokens=record.output_tokens,
                cached_tokens=record.cached_tokens,
                reasoning_tokens=record.reasoning_tokens,
                tool_tokens=record.tool_tokens,
                estimated_usd=record.estimated_usd,
                observed_at=record.observed_at or now,
            )
        )
        inserted += 1

    diagnostics_inserted = 0
    for event in batch.diagnostic_events:
        db.add(
            TelemetryDiagnosticEvent(
                captured_at=now,
                expires_at=event.expires_at(),
                source_signal=event.source_signal,
                event_name=event.event_name,
                conversation_id=event.conversation_id,
                turn_id=event.turn_id,
                payload_json=json.dumps(event.payload, separators=(",", ":")),
                capture_session_id=batch.capture_session_id,
            )
        )
        diagnostics_inserted += 1

    db.commit()
    return {
        "thread_edges_upserted": len(batch.thread_edges),
        "usage_records_inserted": inserted,
        "usage_records_deduplicated": deduplicated,
        "diagnostic_events_inserted": diagnostics_inserted,
        "diagnostic_events_purged": purged,
    }
