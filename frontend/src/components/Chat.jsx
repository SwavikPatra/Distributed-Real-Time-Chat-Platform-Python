import { useCallback, useEffect, useRef, useState } from 'react'
import {
  PAGE_SIZE,
  apiFetch,
  clearSession,
  getToken,
  historyPath,
  newClientMsgId,
  wsUrl,
} from '../api.js'

const BASE_BACKOFF = 500
const MAX_BACKOFF = 8000
const NEAR_BOTTOM_PX = 120
const TYPING_SEND_MS = 1500
const TYPING_LIVE_MS = 3000

function byCreatedAt(a, b) {
  const ta = new Date(a.created_at || 0).getTime()
  const tb = new Date(b.created_at || 0).getTime()
  if (ta !== tb) return ta - tb
  return String(a.id || '').localeCompare(String(b.id || ''))
}

function senderName(msg, members, myId) {
  if (msg.sender_name) return msg.sender_name
  if (members[msg.sender_id]) return members[msg.sender_id]
  if (myId && msg.sender_id === myId) return 'You'
  const raw = String(msg.sender_id || '')
  return raw ? raw.slice(0, 8) : 'Unknown'
}

export default function Chat({ session, groupId, onBack, onLogout }) {
  const [messages, setMessages] = useState([])
  const [members, setMembers] = useState({})
  const [groupName, setGroupName] = useState('')
  const [status, setStatus] = useState('connecting')
  const [error, setError] = useState('')
  const [loadingOlder, setLoadingOlder] = useState(false)
  const [hasOlder, setHasOlder] = useState(true)
  const [draft, setDraft] = useState('')
  const [online, setOnline] = useState(null)
  const [serverId, setServerId] = useState(null)
  const [typing, setTyping] = useState({})

  const wsRef = useRef(null)
  const listRef = useRef(null)
  const endRef = useRef(null)
  const stickToBottomRef = useRef(true)
  const firstOpenRef = useRef(true)
  const outboxRef = useRef([])
  const lastTypingSentRef = useRef(0)

  const merge = useCallback((incoming) => {
    setMessages((current) => {
      const out = current.slice()

      for (const msg of incoming) {
        if (msg.client_msg_id) {
          const idx = out.findIndex((m) => m.client_msg_id === msg.client_msg_id)
          if (idx !== -1) {
            out[idx] = { ...out[idx], ...msg, pending: false, failed: false }
            continue
          }
        }
        if (msg.id && out.some((m) => m.id === msg.id)) continue
        out.push(msg)
      }

      const claimed = new Set()
      for (let i = out.length - 1; i >= 0; i -= 1) {
        const m = out[i]
        if (!m.pending || !session.userId || m.sender_id !== session.userId) continue
        const echo = out.find(
          (o) =>
            !o.pending &&
            !claimed.has(o.id) &&
            o.sender_id === session.userId &&
            o.content === m.content
        )
        if (echo) {
          claimed.add(echo.id)
          out.splice(i, 1)
        }
      }

      return out.sort(byCreatedAt)
    })
  }, [session.userId])

  // loadInitial keeps locally-pending messages (queued while offline) so a
  // reconnect backfill does not wipe bubbles that have not been echoed yet.
  const loadInitial = useCallback(async () => {
    setError('')
    try {
      const data = await apiFetch(historyPath(groupId, { limit: PAGE_SIZE }))
      const list = data.messages || []
      setMessages((current) => {
        const pending = current.filter((m) => m.pending)
        return [...list, ...pending].sort(byCreatedAt)
      })
      setHasOlder(list.length >= PAGE_SIZE)
      stickToBottomRef.current = true
    } catch (err) {
      setError(err.message)
    }
  }, [groupId])

  const loadOlder = useCallback(async () => {
    if (loadingOlder || !hasOlder) return
    const el = listRef.current
    const oldest = messages[0]
    if (!el || !oldest || !oldest.created_at) return

    setLoadingOlder(true)
    stickToBottomRef.current = false
    const prevHeight = el.scrollHeight
    const prevTop = el.scrollTop

    try {
      const data = await apiFetch(
        historyPath(groupId, { limit: PAGE_SIZE, before: oldest.created_at })
      )
      const list = (data.messages || []).slice().sort(byCreatedAt)

      let added = 0
      setMessages((current) => {
        const known = new Set(current.map((m) => m.id))
        const fresh = list.filter((m) => !known.has(m.id))
        added = fresh.length
        return [...fresh, ...current].sort(byCreatedAt)
      })

      if (data.has_more === false || added === 0) setHasOlder(false)

      requestAnimationFrame(() => {
        el.scrollTop = el.scrollHeight - prevHeight + prevTop
      })
    } catch (err) {
      setError(err.message)
    } finally {
      setLoadingOlder(false)
    }
  }, [groupId, hasOlder, loadingOlder, messages])

  useEffect(() => {
    let cancelled = false

    apiFetch(`/api/group/${groupId}`)
      .then((data) => {
        if (cancelled) return
        setGroupName(data.name || '')
        const map = {}
        for (const m of data.members || []) map[m.user_id] = m.username
        setMembers(map)
      })
      .catch(() => {
        if (!cancelled) setGroupName('Group')
      })

    return () => {
      cancelled = true
    }
  }, [groupId])

  useEffect(() => {
    loadInitial()
  }, [loadInitial])

  useEffect(() => {
    let ws = null
    let timer = null
    let attempt = 0
    let stopped = false

    const connect = () => {
      if (stopped) return
      if (!getToken()) {
        clearSession()
        onLogout()
        return
      }
      setStatus(attempt === 0 ? 'connecting' : 'reconnecting')

      ws = new WebSocket(wsUrl(`/ws/groups/${groupId}`))
      wsRef.current = ws

      ws.onopen = () => {
        attempt = 0
        setStatus('online')
        // Flush anything queued while offline, in order, before backfilling.
        const outbox = outboxRef.current
        outboxRef.current = []
        for (const frame of outbox) ws.send(JSON.stringify(frame))
        if (firstOpenRef.current) {
          firstOpenRef.current = false
        } else {
          loadInitial()
        }
      }

      ws.onmessage = (event) => {
        let frame
        try {
          frame = JSON.parse(event.data)
        } catch {
          return
        }
        if (frame.type === 'server') {
          setServerId(frame.server_id || null)
          return
        }
        if (frame.type === 'presence') {
          setOnline(Array.isArray(frame.online) ? frame.online : [])
          return
        }
        if (frame.type === 'typing') {
          if (frame.user_id && frame.user_id !== session.userId) {
            setTyping((prev) => ({
              ...prev,
              [frame.user_id]: { username: frame.username || 'Someone', expires: Date.now() + TYPING_LIVE_MS },
            }))
          }
          return
        }
        if (frame.type && frame.type !== 'message') return
        if (!frame.content) return
        merge([frame])
      }

      ws.onclose = () => {
        if (stopped) return
        setStatus('offline')
        setOnline(null)
        setServerId(null)
        const delay = Math.min(BASE_BACKOFF * 2 ** attempt, MAX_BACKOFF)
        attempt += 1
        timer = setTimeout(connect, delay * (0.7 + Math.random() * 0.6))
      }

      ws.onerror = () => {
        if (ws) ws.close()
      }
    }

    connect()

    return () => {
      stopped = true
      if (timer) clearTimeout(timer)
      if (ws) {
        ws.onclose = null
        ws.close()
      }
      wsRef.current = null
    }
  }, [groupId, loadInitial, merge, session.userId])

  // Drop typing notices once their live window lapses.
  useEffect(() => {
    const id = setInterval(() => {
      setTyping((prev) => {
        const now = Date.now()
        let changed = false
        const next = {}
        for (const [uid, t] of Object.entries(prev)) {
          if (t.expires > now) next[uid] = t
          else changed = true
        }
        return changed ? next : prev
      })
    }, 1000)
    return () => clearInterval(id)
  }, [])

  useEffect(() => {
    const el = listRef.current
    if (!el) return
    const onScroll = () => {
      stickToBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_BOTTOM_PX
      if (el.scrollTop < 80) loadOlder()
    }
    el.addEventListener('scroll', onScroll)
    return () => el.removeEventListener('scroll', onScroll)
  }, [loadOlder])

  useEffect(() => {
    if (stickToBottomRef.current) {
      endRef.current?.scrollIntoView({ block: 'end' })
    }
  }, [messages])

  const notifyTyping = () => {
    const now = Date.now()
    if (now - lastTypingSentRef.current < TYPING_SEND_MS) return
    lastTypingSentRef.current = now
    const ws = wsRef.current
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: 'typing' }))
    }
  }

  const send = (e) => {
    e.preventDefault()
    const content = draft.trim()
    if (!content) return

    const clientMsgId = newClientMsgId()
    const frame = { type: 'message', content, client_msg_id: clientMsgId }

    const ws = wsRef.current
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(frame))
    } else {
      outboxRef.current.push(frame)
    }

    setMessages((current) =>
      [
        ...current,
        {
          id: `pending-${clientMsgId}`,
          client_msg_id: clientMsgId,
          group_id: groupId,
          sender_id: session.userId,
          content,
          created_at: new Date().toISOString(),
          pending: true,
        },
      ].sort(byCreatedAt)
    )
    setDraft('')
  }

  const handleLogout = () => {
    clearSession()
    onLogout()
  }

  const handleLeave = async () => {
    if (!window.confirm(`Leave ${groupName || 'this chat'}?`)) return
    try {
      await apiFetch(`/api/group/${groupId}/members/me`, { method: 'DELETE' })
      onBack()
    } catch (err) {
      setError(err.message)
    }
  }

  const statusLabel =
    status === 'online' ? 'Connected' : status === 'connecting' ? 'Connecting' : 'Reconnecting'

  const onlineNames = (online || [])
    .filter((uid) => uid !== session.userId)
    .map((uid) => members[uid] || uid.slice(0, 8))
  const onlineLabel =
    online === null
      ? ''
      : onlineNames.length === 0
        ? 'Just you online'
        : ['You', ...onlineNames].join(', ') + ' online'

  const typingNames = Object.values(typing).map((t) => t.username)
  const typingLabel =
    typingNames.length === 0
      ? null
      : typingNames.length === 1
        ? `${typingNames[0]} is typing…`
        : `${typingNames.slice(0, 2).join(' and ')}${typingNames.length > 2 ? ` +${typingNames.length - 2}` : ''} are typing…`

  return (
    <div className="screen chat-screen">
      <header className="chat-header">
        <button className="btn btn-ghost" onClick={onBack}>← Back</button>
        <div className="chat-header-title">
          <h1 className="chat-name">{groupName}</h1>
          <div className="chat-header-meta">
            <span className={`connection-status ${status}`}>{statusLabel}</span>
            {serverId && <span className="server-label">via server-{serverId}</span>}
            {onlineLabel && <span className="online-count">{onlineLabel}</span>}
          </div>
        </div>
        <div className="chat-header-actions">
          <button className="btn btn-ghost" onClick={handleLeave}>Leave</button>
          <button className="btn btn-ghost" onClick={handleLogout}>Log out</button>
        </div>
      </header>

      {error && (
        <div className="banner" role="alert">
          <span>{error}</span>
          <button className="btn btn-ghost" onClick={() => setError('')}>Dismiss</button>
        </div>
      )}

      <main className="messages" ref={listRef}>
        {loadingOlder && <div className="load-older">Loading earlier messages...</div>}
        {!loadingOlder && !hasOlder && messages.length > 0 && (
          <div className="load-older">This is the start of the conversation.</div>
        )}

        {messages.length === 0 && !loadingOlder && (
          <p className="empty-state">No messages yet. Say something.</p>
        )}

        {messages.map((m) => {
          const mine = Boolean(session.userId) && m.sender_id === session.userId
          return (
            <div key={m.id} className={`message ${mine ? 'mine' : ''}`}>
              <div className="bubble-wrap">
                {!mine && <span className="sender-name">{senderName(m, members, session.userId)}</span>}
                <div className={`bubble ${m.pending ? 'pending' : ''}`}>{m.content}</div>
                <span className="message-time">
                  {m.created_at
                    ? new Date(m.created_at).toLocaleTimeString([], {
                        hour: 'numeric',
                        minute: '2-digit',
                      })
                    : ''}
                </span>
              </div>
            </div>
          )
        })}
        <div ref={endRef} />
      </main>

      <div className="typing-indicator">{typingLabel || ''}</div>

      <form className="composer" onSubmit={send}>
        <input
          value={draft}
          onChange={(e) => {
            setDraft(e.target.value)
            notifyTyping()
          }}
          placeholder={status === 'online' ? `Message ${groupName}` : `Message ${groupName} (will send when reconnected)`}
        />
        <button type="submit" className="btn btn-primary" disabled={!draft.trim()}>
          Send
        </button>
      </form>
    </div>
  )
}
