# Implementation anchors (Go → Python)

The Obsidian chat notes were not present in this workspace, so only their implementation anchors
are mirrored here. Design sections remain unchanged in the Go repository's `flows/` notes.

- `internal/config/config.go` → `app/config.py` (`Config.from_env`, pool limits 20/10/5m)
- `internal/db/db.go` → `app/db.py` (`create_pool`, `run_migrations`, `schema_migrations` marker)
- `internal/db/migrations/00{1,2,3,4}_*.up.sql` → `app/migrations/` (copied verbatim)
- `internal/middleware/auth.go` → `app/middleware/auth.py` (`parse_token`, `require_user`,
  Bearer header or `?token=`, JWT claim `userID`)
- `internal/middleware/cors.go` → `app/middleware/cors.py`
- `internal/middleware/serverid.go` → `app/middleware/serverid.py`
- `internal/user/{handler,repo,service,model}.go` → `app/user/`
- `internal/group/{handler,repo,service,model,routes}.go` → `app/group/`
- `internal/message/{handler,repo,service,model}.go` → `app/message/`
- `internal/bus/bus.go` → `app/bus.py` (`group:`, `presence:`, 3 s retry, 150 s TTL)
- `internal/ws/hub.go` → `app/ws/hub.py` (actor-owned rooms, no mutex, 1 s presence coalescing)
- `internal/ws/client.go` → `app/ws/client.py` (4096-byte read, 4000-rune content, 54 s ping,
  64-slot client queue)
- `internal/ws/handler.go` → `app/ws/handler.py` (membership before upgrade)
- `cmd/server/main.go` → `app/main.py`, `app/server.py` (lifespan, 15 s drain)

Not ported: the Go load balancer, `/stats`, the Go load generator, and the 50 K measurement.
