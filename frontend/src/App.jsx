import { useEffect, useState } from 'react'
import { getSession, setUnauthorizedHandler } from './api.js'
import Login from './components/Login.jsx'
import Home from './components/Home.jsx'
import Chat from './components/Chat.jsx'

export default function App() {
  const [session, setSession] = useState(() => getSession())
  const [activeGroupId, setActiveGroupId] = useState(null)

  useEffect(() => {
    setUnauthorizedHandler(() => setSession(null))
    return () => setUnauthorizedHandler(null)
  }, [])

  const handleLogin = (next) => setSession(next)
  const handleLogout = () => {
    setSession(null)
    setActiveGroupId(null)
  }

  const openGroup = (id) => setActiveGroupId(id)

  if (!session) {
    return <Login onLogin={handleLogin} />
  }

  if (activeGroupId) {
    return (
      <Chat
        session={session}
        groupId={activeGroupId}
        onBack={() => setActiveGroupId(null)}
        onLogout={handleLogout}
      />
    )
  }

  return <Home session={session} onOpenGroup={openGroup} onLogout={handleLogout} />
}
