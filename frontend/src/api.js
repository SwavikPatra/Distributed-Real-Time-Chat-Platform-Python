const API_BASE = import.meta.env.VITE_API_URL || 'http://localhost:8001'
const WS_BASE = import.meta.env.VITE_WS_URL || API_BASE.replace(/^http/, 'ws')

const TOKEN_KEY = 'chat.token'
const USERNAME_KEY = 'chat.username'

export const PAGE_SIZE = 50

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

let onUnauthorized = null
let lastServerId = null

export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn
}

export function getLastServerId() {
  return lastServerId
}

function decodeJwt(token) {
  if (!token) return null
  const part = token.split('.')[1]
  if (!part) return null
  try {
    const b64 = part.replace(/-/g, '+').replace(/_/g, '/')
    const padded = b64 + '='.repeat((4 - (b64.length % 4)) % 4)
    return JSON.parse(atob(padded))
  } catch {
    return null
  }
}

export function getToken() {
  return sessionStorage.getItem(TOKEN_KEY)
}

export function setSession(token, username) {
  sessionStorage.setItem(TOKEN_KEY, token)
  sessionStorage.setItem(USERNAME_KEY, username)
}

export function clearSession() {
  sessionStorage.removeItem(TOKEN_KEY)
  sessionStorage.removeItem(USERNAME_KEY)
}

export function getSession() {
  const token = getToken()
  if (!token) return null
  const claims = decodeJwt(token)
  if (!claims) return null
  if (claims.exp && claims.exp * 1000 <= Date.now()) return null
  return {
    token,
    userId: claims.userID || null,
    username: sessionStorage.getItem(USERNAME_KEY) || '',
  }
}

export function authHeaders() {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function readBody(res) {
  const text = await res.text()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

export async function apiFetch(path, opts = {}) {
  let res
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...opts,
      headers: {
        'Content-Type': 'application/json',
        ...authHeaders(),
        ...opts.headers,
      },
    })
  } catch {
    throw new ApiError('Cannot reach server. Is the backend running?', 0)
  }

  const body = await readBody(res)

  const sid = res.headers.get('X-Server-ID')
  if (sid) lastServerId = sid

  if (res.status === 401) {
    clearSession()
    if (onUnauthorized) onUnauthorized()
    throw new ApiError('Session expired. Please sign in again.', 401)
  }

  if (!res.ok) {
    throw new ApiError((body && body.error) || `Request failed (${res.status})`, res.status)
  }

  return body
}

export function historyPath(groupId, { limit, before } = {}) {
  const params = new URLSearchParams()
  params.set('limit', String(limit || PAGE_SIZE))
  if (before) params.set('before', before)
  return `/api/group/${groupId}/messages?${params.toString()}`
}

export function wsUrl(path) {
  const token = getToken() || ''
  return `${WS_BASE}${path}?token=${encodeURIComponent(token)}`
}

export function newClientMsgId() {
  if (globalThis.crypto && globalThis.crypto.randomUUID) return globalThis.crypto.randomUUID()
  return `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`
}
