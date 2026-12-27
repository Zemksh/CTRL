# CTRL Plane

CTRL Plane is a small control and telemetry service for Codex agents.

It is designed to help us understand work performed by a root Codex agent and
any subagents it creates. The long-term goal is to connect agent activity to
token usage and cost without storing prompts, tool arguments, outputs, or
other sensitive debugging data permanently.

## What works now

The CTRL Plane API is working for the current capture flow. It can:

- Create a telemetry capture session for a root Codex thread.
- Record user consent.
- Start and stop a capture session.
- Receive OTLP JSON logs, traces, and metrics from the Collector.
- Find root and child agent relationships from thread edges.
- Classify telemetry as `root_agent` or `subagent`.
- Store normalized token, model, duration, success, and estimated-cost data.
- Keep selected raw diagnostic events for a short time only.

Capture sessions are controlled through the database. The Collector can remain
running, but the normalizer only stores long-term telemetry while a session is
active and approved.

## Current flow

```text
Codex
  -> OpenTelemetry Collector
  -> CTRL Plane normalizer
  -> capture-session and thread checks
  -> normalized database records
```

The normalizer stores the relationship between agents as:

```text
child_thread_id -> parent_thread_id
```

This lets us classify child-agent telemetry without relying on runtime fields
such as `service.name`, `originator`, or `app.version`.

## Start the API

From the project directory:

```bash
.venv/bin/uvicorn control-plane.main:app \
  --host 0.0.0.0 \
  --port 8000
```

The API currently provides the capture-session endpoints:

```text
POST /telemetry/capture-sessions
POST /telemetry/capture-sessions/{session_id}/consent
POST /telemetry/capture-sessions/{session_id}/start
POST /telemetry/capture-sessions/{session_id}/stop
```

Create a session using the actual root Codex `conversation.id`:

```bash
curl -X POST http://127.0.0.1:8000/telemetry/capture-sessions \
  -H 'Content-Type: application/json' \
  -d '{
    "root_thread_id": "ACTUAL_ROOT_CONVERSATION_ID",
    "expires_in_seconds": 900
  }'
```

Copy the generated `session_id` from the response, then approve and start it:

```bash
curl -X POST \
  http://127.0.0.1:8000/telemetry/capture-sessions/SESSION_ID/consent \
  -H 'Content-Type: application/json' \
  -d '{"consent_status":"approved"}'

curl -X POST \
  http://127.0.0.1:8000/telemetry/capture-sessions/SESSION_ID/start
```

The session must be active before a subagent is created, otherwise the initial
child-thread edge may be missed.

## Data storage

The service currently uses SQLite with SQLAlchemy and Alembic migrations.

The main telemetry tables are:

- `telemetry_capture_sessions`: capture permission and lifecycle state.
- `telemetry_thread_edges`: child-to-parent agent relationships.
- `telemetry_usage_records`: compact usage and cost records.
- `telemetry_diagnostic_events`: short-lived raw correlation data.

Sensitive fields are intentionally excluded from long-term usage records.

## What we are building toward

The next stages are to make the Collector-to-normalizer path reliable with
real Codex traffic, reconcile duplicate API and metric signals, select one
canonical cost record per logical turn, and provide accurate root-agent versus
subagent cost reporting.

The final system should let us answer questions such as:

- Which agents were created during a task?
- Which root session created each subagent?
- How many tokens did each agent use?
- What was the estimated cost of the root agent versus its subagents?
