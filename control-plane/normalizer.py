"""Convert OTLP/JSON payloads into the compact telemetry ingestion schema.

The Collector remains responsible for receiving OTLP. This module is the
session-aware persistence gate: it only forwards events that belong to an
active, approved capture session.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import CaptureSession, TelemetryThreadEdge
from .schemas import (
    TelemetryBatchIn,
    TelemetryDiagnosticEventIn,
    TelemetryThreadEdgeIn,
    TelemetryUsageRecordIn,
)
from .services.telemetry import ingest_telemetry


SELECTED_EVENTS = {
    "codex.multi_agent.turn.lifecycle",
    "agent.spawn.upsert_thread_spawn_edge",
    "codex.api_request",
    "codex.turn_cost",
}


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _otlp_value(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    for key in ("stringValue", "boolValue", "intValue", "doubleValue", "bytesValue"):
        if key in value:
            return value[key]
    if "arrayValue" in value and isinstance(value["arrayValue"], dict):
        return [_otlp_value(item) for item in value["arrayValue"].get("values", [])]
    if "kvlistValue" in value and isinstance(value["kvlistValue"], dict):
        return _attributes_to_dict(value["kvlistValue"].get("values", []))
    return value


def _attributes_to_dict(attributes: Any) -> dict[str, Any]:
    if isinstance(attributes, dict):
        return {str(key): _otlp_value(value) for key, value in attributes.items()}
    if not isinstance(attributes, list):
        return {}
    result: dict[str, Any] = {}
    for item in attributes:
        if isinstance(item, dict) and "key" in item:
            result[str(item["key"])] = _otlp_value(item.get("value"))
    return result


def _body_fields(body: Any) -> dict[str, Any]:
    body = _otlp_value(body)
    if isinstance(body, dict):
        return body
    if isinstance(body, str):
        try:
            decoded = json.loads(body)
        except json.JSONDecodeError:
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return {}


def _first(fields: dict[str, Any], *names: str) -> Any:
    for name in names:
        value = fields.get(name)
        if value is not None and value != "":
            return value
    return None


def _int_value(value: Any) -> int | None:
    try:
        return None if value is None else int(value)
    except (TypeError, ValueError):
        return None


def _bool_value(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.lower()
        if lowered in {"true", "1", "ok", "success", "succeeded"}:
            return True
        if lowered in {"false", "0", "error", "failed", "failure"}:
            return False
    return None


def _conversation_id(fields: dict[str, Any]) -> str | None:
    value = _first(fields, "conversation.id", "conversation_id", "thread.id", "thread_id")
    return str(value) if value is not None else None


def _turn_id(fields: dict[str, Any]) -> str | None:
    value = _first(fields, "turn.id", "turn_id")
    return str(value) if value is not None else None


def _merge_fields(resource: Any, record: Any, body: Any = None) -> dict[str, Any]:
    fields = _attributes_to_dict(resource.get("attributes", [])) if isinstance(resource, dict) else {}
    if isinstance(record, dict):
        fields.update(_attributes_to_dict(record.get("attributes", [])))
    fields.update(_body_fields(body))
    return fields


def _find_active_session(db: Session, conversation_id: str | None) -> CaptureSession | None:
    if not conversation_id:
        return None
    now = _utc_now_naive()
    session = db.scalar(
        select(CaptureSession).where(
            CaptureSession.root_thread_id == conversation_id,
            CaptureSession.status == "active",
            CaptureSession.consent_status == "approved",
            CaptureSession.expires_at > now,
        )
    )
    if session is not None:
        return session
    return db.scalar(
        select(CaptureSession)
        .join(TelemetryThreadEdge, TelemetryThreadEdge.capture_session_id == CaptureSession.session_id)
        .where(
            TelemetryThreadEdge.child_thread_id == conversation_id,
            CaptureSession.status == "active",
            CaptureSession.consent_status == "approved",
            CaptureSession.expires_at > now,
        )
    )


def _extract_edge(fields: dict[str, Any]) -> tuple[str, str] | None:
    child = _first(fields, "child_thread_id", "child.thread.id", "child_thread.id")
    parent = _first(fields, "parent_thread_id", "parent.thread.id", "parent_thread.id")
    if child is None or parent is None:
        return None
    return str(child), str(parent)


def _is_selected(event_name: str | None, fields: dict[str, Any], signal: str) -> bool:
    if event_name in SELECTED_EVENTS:
        return True
    if signal == "metric":
        return "token" in (event_name or "").lower() or "usage" in (event_name or "").lower()
    lowered = (event_name or "").lower()
    return ("turn" in lowered or "tool" in lowered) and any(
        key in fields for key in ("duration_ms", "duration_ns", "success")
    )


def _usage_record(
    signal: str,
    event_name: str,
    fields: dict[str, Any],
    record: dict[str, Any],
    index: int,
) -> TelemetryUsageRecordIn | None:
    conversation_id = _conversation_id(fields)
    if conversation_id is None:
        return None

    duration_ms = _int_value(_first(fields, "duration_ms"))
    if duration_ms is None:
        duration_ns = _int_value(_first(fields, "duration_ns"))
        duration_ms = duration_ns // 1_000_000 if duration_ns is not None else None

    success = _bool_value(_first(fields, "success"))

    def tokens(*names: str) -> int:
        return max(_int_value(_first(fields, *names)) or 0, 0)

    trace_id = record.get("traceId") or record.get("trace_id")
    span_id = record.get("spanId") or record.get("span_id")
    identity = trace_id or span_id or record.get("timeUnixNano") or index
    return TelemetryUsageRecordIn(
        dedupe_key=f"{signal}:{event_name}:{identity}",
        source_signal=signal,
        source_event_name=event_name,
        metric_name=event_name if signal == "metric" else None,
        operation_name=_first(fields, "operation_name", "tool.name"),
        success=success,
        duration_ms=duration_ms,
        conversation_id=conversation_id,
        turn_id=_turn_id(fields),
        model=_first(fields, "model", "gen_ai.request.model", "model.name"),
        input_tokens=tokens("input_tokens", "usage.input_tokens", "gen_ai.usage.input_tokens"),
        output_tokens=tokens("output_tokens", "usage.output_tokens", "gen_ai.usage.output_tokens"),
        cached_tokens=tokens("cached_tokens", "usage.cached_tokens", "gen_ai.usage.input_cached_tokens"),
        reasoning_tokens=tokens("reasoning_tokens", "usage.reasoning_tokens"),
        tool_tokens=tokens("tool_tokens", "usage.tool_tokens"),
        estimated_usd=_first(fields, "usage.estimated_usd", "estimated_usd"),
    )


def _iter_records(signal: str, payload: dict[str, Any]):
    if signal == "log":
        for resource_log in payload.get("resourceLogs", []):
            resource = resource_log.get("resource", {})
            for scope in resource_log.get("scopeLogs", []):
                for record in scope.get("logRecords", []):
                    yield resource, record, record.get("body"), record.get("eventName")
    elif signal == "trace":
        for resource_span in payload.get("resourceSpans", []):
            resource = resource_span.get("resource", {})
            for scope in resource_span.get("scopeSpans", []):
                for span in scope.get("spans", []):
                    yield resource, span, None, span.get("name")
    elif signal == "metric":
        for resource_metric in payload.get("resourceMetrics", []):
            resource = resource_metric.get("resource", {})
            for scope in resource_metric.get("scopeMetrics", []):
                for metric in scope.get("metrics", []):
                    data_points = []
                    for data_key in (
                        "gauge",
                        "sum",
                        "histogram",
                        "exponentialHistogram",
                        "summary",
                    ):
                        data = metric.get(data_key)
                        if isinstance(data, dict):
                            data_points.extend(data.get("dataPoints", []))
                    if not data_points:
                        yield resource, metric, None, metric.get("name")
                        continue
                    for point in data_points:
                        point_record = dict(metric)
                        point_record["attributes"] = point.get("attributes", [])
                        point_record["metric_point"] = point
                        yield resource, point_record, None, metric.get("name")


def _add_metric_value(fields: dict[str, Any], event_name: str, record: dict[str, Any]) -> None:
    point = record.get("metric_point", {})
    if not isinstance(point, dict):
        return
    value = _first(point, "asInt", "asDouble", "value", "sum")
    if value is None:
        return
    fields["metric.value"] = value
    lowered = event_name.lower()
    if "input" in lowered and "token" in lowered:
        fields.setdefault("input_tokens", value)
    elif "output" in lowered and "token" in lowered:
        fields.setdefault("output_tokens", value)
    elif "cached" in lowered and "token" in lowered:
        fields.setdefault("cached_tokens", value)
    elif "reasoning" in lowered and "token" in lowered:
        fields.setdefault("reasoning_tokens", value)
    elif "tool" in lowered and "token" in lowered:
        fields.setdefault("tool_tokens", value)


def normalize_and_ingest(db: Session, signal: str, payload: dict[str, Any]) -> dict[str, int]:
    batches: dict[Any, TelemetryBatchIn] = {}
    ignored = 0

    for index, (resource, record, body, record_name) in enumerate(_iter_records(signal, payload)):
        fields = _merge_fields(resource, record, body)
        event_name = _first(fields, "event.name", "event_name", "name", "type") or record_name
        if event_name is None or not _is_selected(str(event_name), fields, signal):
            ignored += 1
            continue
        event_name = str(event_name)
        if signal == "metric":
            _add_metric_value(fields, event_name, record)

        edge = _extract_edge(fields)
        session = _find_active_session(db, _conversation_id(fields))
        if session is None and edge is not None:
            session = _find_active_session(db, edge[1])
        if session is None:
            ignored += 1
            continue

        batch = batches.setdefault(
            session.session_id,
            TelemetryBatchIn(
                capture_session_id=session.session_id,
                root_thread_id=session.root_thread_id,
            ),
        )
        if edge is not None:
            batch.thread_edges.append(
                TelemetryThreadEdgeIn(
                    child_thread_id=edge[0],
                    parent_thread_id=edge[1],
                    source_event=event_name,
                )
            )

        usage = _usage_record(signal, event_name, fields, record, index)
        if usage is not None and event_name != "agent.spawn.upsert_thread_spawn_edge":
            batch.usage_records.append(usage)

        batch.diagnostic_events.append(
            TelemetryDiagnosticEventIn(
                source_signal=signal,
                event_name=event_name,
                conversation_id=_conversation_id(fields),
                turn_id=_turn_id(fields),
                payload=record,
            )
        )

    totals = {
        "sessions": len(batches),
        "ignored": ignored,
        "thread_edges_upserted": 0,
        "usage_records_inserted": 0,
        "usage_records_deduplicated": 0,
        "diagnostic_events_inserted": 0,
        "diagnostic_events_purged": 0,
    }
    for batch in batches.values():
        result = ingest_telemetry(db, batch)
        for key in totals:
            if key in result:
                totals[key] += result[key]
    return totals
