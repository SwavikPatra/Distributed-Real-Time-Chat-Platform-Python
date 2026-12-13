import { useCallback, useEffect, useState } from 'react'
import { apiFetch, clearSession, getLastServerId } from '../api.js'

export default function Home({ session, onOpenGroup, onLogout }) {
  const [groups, setGroups] = useState([])
  const [available, setAvailable] = useState([])
  const [newGroupName, setNewGroupName] = useState('')
  const [showCreate, setShowCreate] = useState(false)
  const [loading, setLoading] = useState(true)
  const [creating, setCreating] = useState(false)
  const [joiningId, setJoiningId] = useState(null)
  const [error, setError] = useState('')
  const [serverId, setServerId] = useState(null)

  const fetchGroups = useCallback(async () => {
    setError('')
    try {
      const [mine, others] = await Promise.all([
        apiFetch('/api/group/'),
        apiFetch('/api/group/?available=true'),
      ])
      setGroups(mine.groups || [])
      setAvailable(others.groups || [])
      setServerId(getLastServerId())
    } catch (err) {
      setError(err.message)
      setGroups([])
      setAvailable([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchGroups()
  }, [fetchGroups])

  const handleCreate = async (e) => {
    e.preventDefault()
    const name = newGroupName.trim()
    if (!name) return

    setCreating(true)
    setError('')
    try {
      await apiFetch('/api/group/', {
        method: 'POST',
        body: JSON.stringify({ name }),
      })
      setNewGroupName('')
      setShowCreate(false)
      await fetchGroups()
    } catch (err) {
      setError(err.message)
    } finally {
      setCreating(false)
    }
  }

  const handleJoin = async (id) => {
    setJoiningId(id)
    setError('')
    try {
      await apiFetch(`/api/group/${id}/join`, { method: 'POST' })
      await fetchGroups()
    } catch (err) {
      setError(err.message)
    } finally {
      setJoiningId(null)
    }
  }

  const handleLogout = () => {
    clearSession()
    onLogout()
  }

  return (
    <div className="screen home-screen">
      <header className="topbar">
        <div>
          <h1 className="brand">Distributed Chat</h1>
          <p className="subtitle">
            Signed in as {session.username || 'unknown'}
            {serverId && <span className="server-label"> · via server-{serverId}</span>}
          </p>
        </div>
        <button className="btn btn-ghost" onClick={handleLogout}>Log out</button>
      </header>

      {error && (
        <div className="banner" role="alert">
          <span>{error}</span>
          <button className="btn btn-ghost" onClick={fetchGroups}>Retry</button>
        </div>
      )}

      <main className="chat-list">
        <div className="section-title-row">
          <h2 className="section-title">Chats</h2>
          <button className="btn btn-ghost" onClick={() => setShowCreate(!showCreate)}>
            {showCreate ? 'Cancel' : '+ New'}
          </button>
        </div>

        {showCreate && (
          <form className="create-group-form" onSubmit={handleCreate}>
            <input
              value={newGroupName}
              onChange={(e) => setNewGroupName(e.target.value)}
              placeholder="Group name"
              autoFocus
            />
            <button type="submit" className="btn btn-primary" disabled={creating || !newGroupName.trim()}>
              {creating ? 'Creating...' : 'Create'}
            </button>
          </form>
        )}

        {loading && <p className="empty-state">Loading chats...</p>}

        {!loading && !error && groups.length === 0 && (
          <p className="empty-state">No groups yet. Create one to get started.</p>
        )}

        {groups.map((group) => (
          <button key={group.id} className="chat-row" onClick={() => onOpenGroup(group.id)}>
            <div className="avatar-group">
              <span className="avatar" style={{ background: '#7c5cff' }}>
                {group.name[0]}
              </span>
            </div>
            <div className="chat-row-info">
              <div className="chat-row-top">
                <span className="chat-name">{group.name}</span>
              </div>
            </div>
          </button>
        ))}

        {!loading && !error && available.length > 0 && (
          <>
            <h2 className="section-title">Other chats</h2>
            {available.map((group) => (
              <div key={group.id} className="chat-row">
                <div className="avatar-group">
                  <span className="avatar" style={{ background: '#3d3d4a' }}>
                    {group.name[0]}
                  </span>
                </div>
                <div className="chat-row-info">
                  <div className="chat-row-top">
                    <span className="chat-name">{group.name}</span>
                  </div>
                </div>
                <button
                  className="btn btn-primary"
                  onClick={() => handleJoin(group.id)}
                  disabled={joiningId === group.id}
                >
                  {joiningId === group.id ? 'Joining...' : 'Join'}
                </button>
              </div>
            ))}
          </>
        )}
      </main>
    </div>
  )
}
