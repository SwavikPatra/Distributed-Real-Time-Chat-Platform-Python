# WebSocket Protocol Contract

Pinned by the frontend on the M1 pass. The backend must implement exactly this
or `Chat.jsx` will not receive messages.

## Endpoint

```
GET /ws/groups/:groupID?token=<jwt>
```

Upgrade is rejected with `401` if the JWT is missing, invalid, or expired. The
frontend does not send an `Authorization` header on the upgrade (browsers cannot
set one), so the token must be read from the query string.

## Client → Server

```json
{ "type": "message", "content": "hello", "client_msg_id": "uuid-v4" }
{ "type": "typing" }
```

| Field | Type | Required | Notes |
|---|---|---|---|
| `type` | string | yes | `"message"` or `"typing"`. |
| `content` | string | for message | Non-empty after trim. Server caps length (4000 chars). |
| `client_msg_id` | string | no | Client-generated UUID used for optimistic-UI reconciliation. **Echo it back.** |

`client_msg_id` is optional in the wire format but the server echoes it
whenever present. The client falls back to matching on `sender_id` + `content`
if it is missing, which is lossy when a user sends the same text twice in a row.

A `typing` frame has no other fields. The server relays it to the rest of the
group at most once per second per connection (throttled server-side); the
client also throttles sends to one per 1.5s.

## Server → Client

Broadcast to every socket subscribed to that group, **including the sender's own
socket** (this is what reconciles the optimistic bubble).

```json
{
  "type": "message",
  "id": "uuid",
  "group_id": "uuid",
  "sender_id": "uuid",
  "sender_name": "alice",
  "content": "hello",
  "created_at": "2026-09-27T10:42:03.123456Z",
  "client_msg_id": "uuid-v4"
}
```

| Field | Required | Notes |
|---|---|---|
| `type` | yes | `"message"`. Frames with any other `type` are ignored by the M1 client, so presence/typing frames can be added in M3 without breaking it. |
| `id` | yes | Server-assigned. Primary dedup key across reconnect + backfill. |
| `sender_id` | yes | UUID string. The client compares this against the `userID` claim to decide bubble alignment. |
| `sender_name` | no | Username. Optional — the client resolves names from the group detail member list and falls back to a short UUID. |
| `created_at` | yes | RFC3339. Used for sort order, so it must be the DB value, not a client clock. |
| `client_msg_id` | no | Echo of the client's value. |

A message frame may also arrive without a `type` field; the client treats a
frame with a `content` field and no `type` as a message.

### Presence frame

Sent whenever the set of online members for the group changes (connect or
disconnect). Also delivered to a client right after it joins.

```json
{ "type": "presence", "group_id": "uuid", "online": ["uuid-a", "uuid-b"] }
```

`online` is the deduplicated list of user IDs with a live connection (a user
with several tabs appears once). Backed by a Redis sorted set scored on
last-seen; a connection refreshes on every WS ping (~54s) and is dropped after
150s without a refresh, so a hard-killed server's users fall out of the list
without an explicit disconnect.

### Typing frame

Relayed to every member of the group when someone is typing.

```json
{ "type": "typing", "group_id": "uuid", "user_id": "uuid", "username": "alice" }
```

The client shows a "X is typing…" line for ~3s after each frame and ignores
frames from itself.

## Ordering and durability

Per PRD §8, a message must be committed to Postgres **before** it is fan-out.
Sequence on the server:

1. Validate frame + membership.
2. `INSERT` into `messages` with `RETURNING id, created_at`.
3. Publish the frame to the Redis `group:<id>` channel (M2).

There is no direct local broadcast: the writing server is subscribed like every
other server, so its own clients receive the message on the same path (a Redis
round-trip). One delivery pipeline, no duplicate-suppression logic.

Redis pub/sub is fire-and-forget — a server that is down (or reconnecting)
misses frames its clients would have seen. Those clients recover via the
history backfill that already runs on reconnect.

## REST contract used by the client

### `GET /api/group/:groupID/messages?limit=<n>&before=<rfc3339>`

```json
{ "messages": [ { "id": "...", "group_id": "...", "sender_id": "...", "content": "...", "created_at": "..." } ],
  "has_more": true }
```

- `limit` defaults to 50, clamped to a max of 100; invalid `limit`/`before` → 400.
- `before` is an exclusive cursor on `created_at`; return rows strictly older.
- `has_more` is computed server-side by reading `limit + 1` rows.
- Requires membership; non-members get 403.
- The client **sorts by `created_at` client-side**, so the server may return
  either order. The implementation returns `DESC`.

The `idx_messages_group_created` index on `(group_id, created_at DESC)` supports
the cursor. The implementation lives in `internal/group/repo.go` (`history`);
the old `message.Repo.History` method, which paginated on `id < $2` against a
random v4 UUID, has been removed.

### `GET /api/group/:groupID`

Returns `{ id, name, created_by, created_at, members: [{ user_id, username, joined_at }] }`.
The client builds its `sender_id` → `username` map from this, which is why
history rows do not need a username join.

## Offline send queue (M3)

The composer stays enabled while the socket is down. Messages typed offline are
queued client-side (with a pending bubble) and flushed, in order, on reconnect.
The backfill on reconnect preserves pending bubbles so they are not wiped before
their echoes arrive.
