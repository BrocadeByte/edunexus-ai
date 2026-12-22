# EduNexus AI Agent

The production AI service for EduNexus, implemented with FastAPI and LangGraph. It is the only service registered as `ai-agent-service` on port `8094`.

[Platform overview](../README.md) · [Context memory](CONTEXT_MEMORY.md) · [Database migrations](migrations/README.md) · [Tests](tests/)

## Implemented scope

- Phase A engineering foundation: configuration, logging, errors, health checks, authentication, request IDs, lifecycle, and dependency injection.
- Phase B chat: Java-compatible `/chat` APIs and SSE events, LangGraph structured routing, five specialized Agent nodes, and model failure handling.
- Phase C sessions: owned session APIs, async SQLAlchemy persistence, per-message/run records, and Alembic migration.
- Phase D tools: Agent-scoped tool registry, server-injected user context, course/search/learning/trade adapters, side-effect policy, durable audit, one-time confirmation tokens, and idempotent deterministic order execution.
- Phase E Redis: TTL-backed run state, same-instance events, Redis Pub/Sub cross-instance cancellation, readiness checks, and lifecycle cleanup.
- Session context memory: incremental MySQL summaries with atomic coverage cursors, original-message recall, displayed course state, per-session leases and complete model-input budgets. See [configuration and operation](CONTEXT_MEMORY.md).

## Tool confirmation flow

`pre_place_order` is a `PREVIEW` tool and never writes an order. The deployed portal receives the existing `prePlaceOrder` card in SSE `1003`; this change does not add confirmation credentials to that public payload. The backend's separate deterministic confirmation API requires an explicit user action and a valid short-lived token:

```http
POST /tool-confirmations/{confirmationId}/execute
Content-Type: application/json

{"confirmationToken":"..."}
```

The final `place_order` operation is not registered with the model. The deterministic confirmation endpoint verifies ownership, token, expiry and argument hash, then executes once with a stable idempotency key.

## Local setup

Python 3.11 through 3.13 is supported.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item env.example.zh-CN .env }
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m uvicorn app.main:app --host 0.0.0.0 --port 8094
```

OpenAPI is available at `http://127.0.0.1:8094/docs` and liveness at `http://127.0.0.1:8094/health/live`.

## Tests

```powershell
.\.venv\Scripts\python -m pytest
```

Unit tests do not require MySQL, Redis, Elasticsearch, Nacos, or a model API key. Configure the values documented in `env.example.zh-CN` before integration testing. Never commit API keys or production credentials.

## Chat history and stream behavior

Use `GET /session/{session_id}/messages?limit=30` for new clients. The gateway adds the
`/ais` prefix and wraps the result in `data`. The first page contains the newest visible
messages in chronological order. Prepend older pages by passing the returned
`nextBefore` as the exclusive `before` cursor. Stop at `null`. The default limit is 30,
with a range of 1–100. The original `GET /session/{session_id}` still returns the full
list for existing clients and therefore still incurs the cost of a full response.

Text streams as event 1001. Event 1003 is emitted only after the final answer and
public card parameters have been committed together with the run status. A failed
commit emits 1004 without the card. Event 1002 terminates the stream. A local event
and Redis Pub/Sub signal cancellation. A one-second fallback checks ownership and
cancellation even while the model is silent. Writes still check the lease. If Redis
cleanup fails, local waiters are released and remote keys expire according to their TTL.

## Request metrics

Filter structured logs by `event=chat_request_metrics` and `request_id`.
`first_text_ms` measures time to the first non-empty SSE text chunk, excluding
heartbeats. It is null for requests with no streamed text. `total_ms` includes cleanup.
`stage_ms`, `stage_calls` and `stage_failures` group timings and counts by stage,
including `prepare`, `context`, `graph`, `model.summary`, `model.routing`,
`model.answer`, `tool.<name>`, `persist` and `cleanup` when applicable.
Stages can overlap or nest, and graph time includes downstream backpressure.
Do not sum stages to derive wall time. `redis_checks` counts request guard checks,
excluding acquisition, renewal, Pub/Sub and cleanup. Token totals are null when
provider usage is incomplete. The metrics event excludes prompts, answers and tool arguments.

## Cross-session learning memory

Run `python -m alembic upgrade head` before enabling `LONG_TERM_MEMORY_ENABLED=true`.
Disabled by default. This adds one `user_memory` table and an indexed pending flag
on `chat_message`. Existing messages are excluded. No extra model calls are made.

- In session chat, start a request with **记住** or **请记住** to save a supported
  preference immediately. The confirmation lists the phrases actually saved.
- When a summary advances, evaluate the newly covered user messages. A background
  scan every minute handles completed turns after 30 minutes without session activity.
  Only new user statements are eligible. The latest source message ID wins per field.
- Extraction uses conservative Chinese phrase patterns for background, skills,
  study times, goals, direction, interests, language and learning style. Complex
  descriptions can be missed. Set a new preference to replace an existing one.
- Answer generation uses the authenticated user's profile when space permits.
  Stateless `/chat/text`, routing and deterministic shortcuts do not use it.
  Redis caches profiles for at most five minutes and invalidates them on update.
  Expiry hides stale entries without deleting chat history. Deleting a conversation
  does not clear previously saved cross-session preferences.
