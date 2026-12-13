# Porting Plan — Chat Platform → Python / FastAPI

Goal: same architecture, same API/WS contract, Python implementation. Frontend and SQL migrations are reused verbatim.

Source of truth: `../Distributed Real-Time Chat Platform/`
- Code: `backend/internal/{user,group,message,ws,bus,middleware,server,config,db}`, `backend/cmd/server/main.go`
- Contract: `ws-protocol.md`, `m1-todo.md`, `Distributed chat project/README.md` (Obsidian vault)
- Do **not** copy `backend.md` / `loadbalancer.md` — they are stale scaffold docs (integer IDs, `/api/signup`, `id <` cursor).

Non-goals:
- Do not port the Go load balancer. Use `uvicorn --workers 3` (+ nginx only if needed).
- Do not rewrite the frontend. It talks to `VITE_API_URL` / `VITE_WS_URL`; point it at the Python server.
- Do not change the DB schema. Copy `backend/internal/db/migrations/00{1,2,3,4}_*.up.sql` as-is (pgcrypto `gen_random_uuid()`, UUID keys, `idx_messages_group_created`).
- Do not re-do the 50K claim. It was measured on Go. Either re-run a smaller test here or attribute it explicitly.

Stack: Python 3.12, FastAPI + Pydantic v2, `asyncpg` (raw SQL, mirrors `lib/pq`), `redis.asyncio`, `bcrypt`, `PyJWT`, `uvicorn`, `pytest`, `pytest-asyncio`, `ruff`.

Layout (mirrors Go modules so notes map 1:1):
```
app/
  main.py          # cmd/server/main.go
  config.py        # internal/config
  db.py            # internal/db + migrations runner
  bus.py           # internal/bus  (Redis pub/sub)
  server.py        # internal/server (lifespan, shutdown)
  middleware/      # auth.py, cors.py, serverid.py
  user/            # model, repo, service, handler, routes
  group/           # model, repo, service, handler, routes
  message/         # model, repo, service, handler, routes
  ws/              # hub.py, client.py, handler.py
migrations/        # copied .up.sql files
tests/
docker-compose.yml # Postgres + Redis (copy from Go repo)
.env.example
requirements.txt / pyproject.toml
README.md
```

Hard rules:
- Every step ends with **tests → build check → commit → push**. Never carry a red build into the next step.
- Tests are small: 3–7 cases per step (basic happy path + 2–3 extras). No exhaustive suites.
- No sync DB/Redis calls inside `async` paths — one blocked loop stalls every socket.
- Keep constants from the Go README: JWT 24h, history 50 (max 100), WS 4000 runes / 4096-byte read limit, ping 54s vs 60s timeout, presence 150s window, server typing throttle 1s, shutdown 15s, DB pool 20 open / 10 idle / 5m idle.
- Simplifications vs Go: no hub mutex (the event loop owns state), presence published per connect/disconnect instead of a 1s coalesced snapshot (add coalescing only if needed), no `/stats`, no ported load generator, no extra server-side typing values (the 1.5s/3s values live in the unchanged frontend).

### Standard verify + push (end of every step)
```bash
python -m compileall -q app \
  && ruff check app \
  && pytest -q \
  && git add -A \
  && git commit -m "step N - <name>" \
  && git push
```
At step 0, use `git push -u origin master` once to set upstream; later steps use `git push`.
`pytest -q` exiting 5 ("no tests ran") is only acceptable at step 0. `.env` is gitignored — never push secrets.

---

## Step 0 — Bootstrap
Work:
1. `python3 -m venv .venv && source .venv/bin/activate`
2. Write `requirements.txt`, `.env.example`, `docker-compose.yml` (copy), `pytest.ini` (asyncio_mode=auto).
3. Create the folder layout above + empty `__init__.py` files.
4. Copy migrations `001-004 *.up.sql` and `ws-protocol.md`.
5. Add `.gitignore` (`.venv/`, `__pycache__/`, `.env`, `*.pyc`).

Tests — `tests/test_smoke.py` (3 cases):
- `app` imports without error
- `GET /health` → 200 `{"ok":true}` via `TestClient`
- unknown route → 404, not 500

Verify: `pytest -q tests/test_smoke.py && python -m compileall -q app && ruff check app && git add -A && git commit -m "step 0 - bootstrap" && git push -u origin master`

## Step 1 — Config + DB + migrations runner
Source: `internal/config/config.go` (41), `internal/db/db.go` (58).
Work:
1. `Config` from env: `DATABASE_URL` (required), `REDIS_ADDR`, `JWT_SECRET`, `PORT`, `SERVER_ID`.
2. `asyncpg` pool with the Go limits; startup reads sorted `migrations/*.up.sql` and applies them (idempotent marker table).
3. Lifespan hook: connect → migrate → yield → close.
4. Add `GET /health` only. Do not add `/stats` — it existed for the Go load generator, which is not being ported.

Tests — `tests/test_db.py` (4 cases, docker Postgres):
- 4 tables exist after startup
- `idx_messages_group_created` exists
- second startup is a no-op (migration marker works)
- config reads the 20 / 10 / 5m pool limits

Verify: `pytest -q tests/test_db.py && python -m compileall -q app && ruff check app && git add -A && git commit -m "step 1 - config and database" && git push`

## Step 2 — Auth
Source: `internal/user/{handler,repo,service}.go`, `internal/middleware/auth.go` (97).
Work:
1. `POST /api/auth/signup` `{user_name,email,password}` → bcrypt + insert; `POST /api/auth/login` → verify + PyJWT HS256 24h with claim `userID`.
2. Auth dependency: Bearer header **or** `?token=` for the WS upgrade. Return 401 vs 403 correctly.
3. Error mapping: 400 bad body, 401 token, 404 missing, 409 duplicate.

Tests — `tests/test_auth.py` (7 cases):
- signup → 201
- duplicate email/username → 409
- login → 200 with JWT
- wrong password → 401
- protected route without token → 401
- `?token=` accepted on a test route
- decoded JWT `userID` equals the inserted user id

Verify: `pytest -q tests/test_auth.py && python -m compileall -q app && ruff check app && git add -A && git commit -m "step 2 - auth" && git push`

## Step 3 — Groups + messages REST
Source: `internal/group/*` (640 lines total), `internal/message/*` (151).
Work:
1. `POST/GET /api/group/`, `GET /api/group/:id`, `POST /:id/join`, `POST /:id/members`, `DELETE /:id/members/me`.
2. `GET /api/group/:id/messages?limit=&before=` — cursor is `created_at` (RFC3339), `has_more`; index is `(group_id, created_at DESC)`.
3. `POST /api/message/:id` — **saves only**, no fan-out (same as Go).
4. Every per-group route gated by `memberships` (401 unauthenticated, 403 non-member, 404 missing group).

Tests — `tests/test_groups.py` (7 cases):
- create group → 201 and creator auto-added as member
- list returns only the user's groups
- `?available=true` returns groups not joined
- join is idempotent (two calls, one membership row)
- history page size 50 with `has_more`
- `before` cursor stable when a new message arrives mid-page
- membership matrix: no token 401, non-member 403, missing group 404

Verify: `pytest -q tests/test_groups.py && python -m compileall -q app && ruff check app && git add -A && git commit -m "step 3 - groups and messages" && git push`

## Step 4 — Redis pub/sub bus
Source: `internal/bus/bus.go` (191).
Work:
1. `publish(group_id, frame)` to `group:<id>`; `PSUBSCRIBE group:*` in a background task with reconnect every 3s.
2. Publish timeout 3s; failures logged, never fail the send (message is already in Postgres).
3. **All** delivery goes through Redis including the sender's echo — do not broadcast locally.

Tests — `tests/test_bus.py` (4 cases):
- publish on bus A, receive on bus B
- frames for group X never reach a subscriber only on group Y
- subscriber reconnects after a forced disconnect
- publish with Redis down logs but does not raise

Verify: `pytest -q tests/test_bus.py && python -m compileall -q app && ruff check app && git add -A && git commit -m "step 4 - redis bus" && git push`

## Step 5 — WebSocket hub
Source: `internal/ws/{hub,client,handler}.go` (752 lines), `hub_test.go` (174).
Work:
1. `GET /ws/groups/:id?token=<jwt>`: membership check **before** accept (101).
2. Hub: one `asyncio.Task` owns the client map, mutated via `asyncio.Queue` (actor pattern); **no mutex** — the event loop serializes ownership. Per-group rooms, lazy create/evict.
3. Client read pump: validate (4000 runes / 4096-byte read limit) → save to Postgres → publish to Redis. Write pump: 54s ping, slow-client eviction.
4. Registration/unregistration on connect/disconnect; sender receives its own echo via Redis.
5. Broadcast queue 256, client send buffer 64.

Tests — `tests/test_ws_hub.py` (7 cases, port from `hub_test.go`):
- concurrent register/unregister leaves a consistent room
- broadcast reaches only the sender's group room
- sender receives its own echo (via Redis, not local shortcut)
- slow client is evicted when its buffer fills
- non-member is rejected before the 101 upgrade
- 100 sequential messages arrive in order
- a >4000-rune frame is rejected

Verify: `pytest -q tests/test_ws_hub.py && python -m compileall -q app && ruff check app && git add -A && git commit -m "step 5 - websocket hub" && git push`

## Step 6 — Presence + typing
Source: Obsidian notes `presence and typing/04a–04d`, `Hub system/06b`.
Work:
1. `presence:<group>` ZSET, member `userID:connID`, score = last-seen Unix time; `ZADD` on activity, `ZREM` on disconnect, 150s time window cleanup. Publish presence on each connect/disconnect; add 1s coalescing only if publish volume becomes a problem — no contract change either way.
2. Typing frames ride the same Redis channel; server-side throttle 1s only. The 1.5s client throttle and 3s display window are frontend values and unchanged.

Tests — `tests/test_presence.py` (5 cases):
- two connections → roster size 2
- one disconnects → roster shrinks after the window
- stale scores are pruned past 150s
- typing frame relayed to the other member
- second typing frame inside 1s is dropped

Verify: `pytest -q tests/test_presence.py && python -m compileall -q app && ruff check app && git add -A && git commit -m "step 6 - presence and typing" && git push`

## Step 7 — Reliability / contract parity
Work:
1. Frontend unchanged: optimistic bubble + `client_msg_id` reconciliation, offline outbox, reconnect 500ms→8s backoff + jitter, history backfill.
2. Point the existing React app at the Python server and walk the full flow.
3. Diff the JSON frames against `ws-protocol.md` — no field renames.

Tests — `tests/test_contract.py` (3 cases):
- end-to-end: signup → group → two sockets → message → history
- reconnect after socket drop flushes the outbox and backfills history
- every emitted frame's keys match `ws-protocol.md`

Verify: `pytest -q tests/test_contract.py && python -m compileall -q app && ruff check app && git add -A && git commit -m "step 7 - contract parity" && git push`

## Step 8 — Shutdown + multi-worker
Work:
1. SIGTERM → stop accepting, drain in-flight (15s), close sockets, close pool/Redis.
2. Run 3 workers (`uvicorn app.main:app --workers 3 --port 8001`); verify no sticky sessions needed — every worker subscribes to `group:*`.

Tests — `tests/test_workers.py` (3 cases):
- 3 workers start and all subscribe to `group:*`
- kill one mid-traffic → clients reconnect and still receive all messages
- SIGTERM drains in-flight work before closing sockets

Verify: `pytest -q tests/test_workers.py && python -m compileall -q app && ruff check app && git add -A && git commit -m "step 8 - workers and graceful shutdown" && git push`

## Step 9 — Load test (optional)
Work:
1. Do not port the 623-line Go generator (or its `/stats` endpoint); use `locust` or a small `websockets` asyncio script.
2. Graduated: 100 → 1K → 5K → 10K. Record p50/p99, loss %, memory/conn.
3. Do **not** claim 50K unless you actually run it. State: "50K / p99 299ms / 0% loss was measured on the Go implementation."

Tests — `tests/test_load.py` (3 cases):
- 100 connections connect and exchange one message each
- loss % is 0 at 100 connections
- metrics report (p50/p99/memory) is written to a file

Verify: `pytest -q tests/test_load.py && python -m compileall -q app && ruff check app && git add -A && git commit -m "step 9 - load test" && git push`

## Step 10 — Docs + resume line
Work:
1. `README.md`: architecture, run instructions, contract, honest limitations.
2. Sync only the **implementation anchors** in the Obsidian chat notes (module paths → Python); keep the design sections unchanged.
3. Resume line: *"Distributed Real-Time Chat Platform — FastAPI, Redis pub/sub, Postgres, WebSockets. Horizontally scalable, 3 workers, no sticky sessions, presence + offline backfill."* Second line: Go reference implementation, 50K connections validated.

Tests — `tests/test_docs.py` (3 cases):
- README contains run commands and the architecture diagram
- resume attribution says 50K was measured on Go, not Python
- git remote is the expected GitHub URL

Verify: `pytest -q tests/test_docs.py && python -m compileall -q app && ruff check app && git add -A && git commit -m "step 10 - docs" && git push`

---

## Definition of done
- All 11 step commits pushed to `origin`.
- `ruff check app` and `pytest -q` green at the final step.
- Frontend works unchanged against the Python server.
- 3 workers exchange messages across processes with zero loss.
- No stale numbers or Go-only claims in the README / notes.
