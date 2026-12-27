# Ctrlplane

## Telemetry storage schema

`POST /telemetry/ingest` accepts already-normalized telemetry batches. The
endpoint is intentionally separate from the OTLP Collector: the Collector can
capture raw OTLP temporarily, while a normalizer forwards only the selected
records to this endpoint.

The database stores three telemetry tables:

- `telemetry_thread_edges`: the `child_thread_id -> parent_thread_id` map from
  `agent.spawn.upsert_thread_spawn_edge`.
- `telemetry_usage_records`: compact usage observations containing the
  conversation, turn, model, token counts, estimated USD, source event, and
  dedupe key. It also has compact `success`/`duration_ms` fields for selected
  turn/tool events. `logical_turn_key` groups API, turn-cost, and metric
  observations; `is_canonical` must be selected by reconciliation before
  calculating spend.
- `telemetry_diagnostic_events`: raw correlation events with an explicit TTL.
  Expired rows are purged whenever `/telemetry/ingest` receives a batch.

Usage classification is based only on thread lineage:

```text
conversation.id is a known child thread -> subagent
conversation.id equals root_thread_id   -> root_agent
otherwise                               -> unclassified
```

Sensitive or noisy fields such as prompts, tool arguments/results, email,
account ID, cwd, source-code metadata, and app-server RPC spans are not columns
in the long-lived usage table. They may exist only in the expiring diagnostic
payload.
