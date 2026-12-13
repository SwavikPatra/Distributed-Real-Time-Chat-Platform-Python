# Distributed Real-Time Chat Platform — Python / FastAPI port

A Python port of the Go chat platform. Same architecture, same REST contract, same WebSocket
frame contract. The React frontend and SQL migrations are reused verbatim.

Resume line:

> Distributed Real-Time Chat Platform — FastAPI, Redis pub/sub, Postgres, WebSockets. Horizontally
> scalable, 3 workers, no sticky sessions, presence + offline backfill.
>
> Go reference implementation: 50K connections validated (p99 299 ms, 0% loss). **Those numbers
> were measured on the Go implementation, not on this Python port.**

## Architecture

```
Browser (React — frontend/src, unchanged)
        |
        | REST: /api/auth/*, /api/group/*, /api/message/*, /health
        | WS:   /ws/groups/:id?token=<jwt>
        v
+--------------------------------------------------------------+
| uvicorn workers (app.main:app), 3 by default                  |
|   FastAPI routes + WS endpoint                                |
|   Hub: one asyncio.Task owns all rooms, commands via Queue    |
|   Client: read pump (validate -> save -> publish)             |
|           write pump (64-slot queue, 54 s ping)               |
+------------------------------+-------------------------------+
                               | PUBLISH group:<group_id>
                               v
                     Redis pub/sub  (PSUBSCRIBE group:*)
                               |
        +----------------------+----------------------+
        v                      v                      v
   uvicorn worker 1       uvicorn worker 2       uvicorn worker 3
        \                      |                      /
         +---------------------+---------------------+
                               |
                               v
                    PostgreSQL  (asyncpg pool 20/10/5m)
                    users | groups | memberships | messages
                    index: (group_id, created_at DESC)
```

Every worker subscribes to `group:*`, so no sticky sessions are required. The publishing worker
also receives its own message through Redis — there is exactly one delivery path.

Module map (mirrors the Go `internal/` packages):

| Go | Python |
| --- | --- |
| `cmd/server/main.go` | `app/main.py` |
| `internal/config` | `app/config.py` |
| `internal/db` | `app/db.py`, `app/migrations/*.up.sql` |
| `internal/server` | `app/server.py` |
| `internal/middleware` | `app/middleware/{auth,cors,serverid}.py` |
| `internal/user` | `app/user/{model,repo,service,handler,routes}.py` |
| `internal/group` | `app/group/{model,repo,service,handler,routes}.py` |
| `internal/message` | `app/message/{model,repo,service,handler,routes}.py` |
| `internal/bus` | `app/bus.py` |
| `internal/ws` | `app/ws/{hub,client,handler}.py` |

## Run

```bash
docker compose up -d                       # Postgres 16 + Redis 7
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                       # set DATABASE_URL password, JWT_SECRET
uvicorn app.main:app --workers 3 --port 8001
```

Or `python -m app.main` to run the same 3-worker command with a 15 s graceful shutdown.

Frontend (copied verbatim from the Go repo):

```bash
cd frontend
npm install
npm run dev                                # VITE_API_URL=http://localhost:8001
```

`frontend/src/api.js` resolves `VITE_WS_URL` from `VITE_API_URL` (`http` → `ws`) when unset.

Health check: `GET http://localhost:8001/health` → `{"ok": true}`. Every response carries
`X-Server-ID`.

## Contract

REST:

- `POST /api/auth/signup` `{user_name,email,password}` → 201
- `POST /api/auth/login` `{user_name,password}` → `200 {message,token}`
- `GET/POST /api/group/`, `GET /api/group/:id`, `POST /:id/join`,
  `POST /:id/members`, `DELETE /:id/members/me`
- `GET /api/group/:id/messages?limit=50&before=<RFC3339>` → `{messages, has_more}`
  (`before` is an exclusive `created_at` cursor; max limit 100)
- `POST /api/message/:id` `{content}` → 201 (persists only; no fan-out)

WebSocket `GET /ws/groups/:id?token=<jwt>` (membership checked before upgrade). Full field-level
contract is in [`ws-protocol.md`](ws-protocol.md). Frames:

```json
{"type":"message","id":"uuid","group_id":"uuid","sender_id":"uuid","sender_name":"alice",
 "content":"hello","created_at":"2026-...Z","client_msg_id":"uuid"}
{"type":"presence","group_id":"uuid","online":["uuid", "..."]}
{"type":"typing","group_id":"uuid","user_id":"uuid","username":"alice"}
{"type":"server","server_id":"python-1"}
{"type":"error","error":"empty message"}
```

Client → server: `{"type":"message","content":"...","client_msg_id":"..."}` and
`{"type":"typing"}`. Limits: 4000 runes / 4096-byte read, 54 s ping vs 60 s timeout, 1 s server
typing throttle (client 1.5 s / 3 s display), 150 s presence window, 15 s shutdown drain.

## Verification

```bash
ruff check app loadtest
python -m compileall -q app loadtest
pytest -q
```

49 tests across steps 0–10 cover auth, groups/history, Redis fan-out and reconnect, the WS hub,
presence/typing, contract parity, 3-worker behavior and graceful shutdown, load-script behavior,
and docs. Two load generators are included: `loadtest/load.py` (asyncio, one-shot echoes) and
`loadtest/locustfile.py` (Locust, REST + WS tasks). Actual measured numbers and limits are in
[`loadtest/RESULTS.md`](loadtest/RESULTS.md).

## Honest limitations

- **50K / p99 299 ms / 0 % loss was measured on the Go implementation.** The only Python numbers
  available are local runs: 100 one-shot echoes (p50 ≈ 385 ms, p99 ≈ 574 ms) and 100/500-user
  Locust runs with 0% failures (p99 17 ms / 50 ms, see `loadtest/RESULTS.md`) on one machine with
  three uvicorn workers. The 1K Locust tier was generator-CPU-bound and is not claimed.
- The Go load balancer was deliberately not ported. Use `uvicorn --workers 3` and add nginx only if
  you need a single public port / TLS termination.
- Redis pub/sub is fire-and-forget. Clients recover via history backfill after a disconnect;
  there is no `/stats` endpoint (it existed only for the Go load generator).
- The JWT travels in the WS query string (browsers cannot set headers on upgrade), so avoid
  logging full upgrade URLs in a public deployment.
- Presence rosters are coalesced into one publish per group per second; multiple tabs from one
  user are deduplicated in the `online` list.
- SQL migrations are copied unchanged from the Go project (`gen_random_uuid()`, UUID keys,
  `idx_messages_group_created`) and applied idempotently via a `schema_migrations` marker table.
