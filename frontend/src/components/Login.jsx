import { useState } from 'react'
import { apiFetch, setSession, getSession } from '../api.js'

export default function Login({ onLogin }) {
  const [isSignup, setIsSignup] = useState(false)
  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')
    setLoading(true)

    try {
      if (isSignup) {
        await apiFetch('/api/auth/signup', {
          method: 'POST',
          body: JSON.stringify({ user_name: username, email, password }),
        })
      }

      const data = await apiFetch('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ user_name: username, password }),
      })

      setSession(data.token, username)
      onLogin(getSession())
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="screen auth-screen">
      <form className="card auth-card" onSubmit={handleSubmit}>
        <h1 className="brand">Distributed Chat</h1>
        <p className="subtitle">{isSignup ? 'Create an account' : 'Sign in to continue'}</p>

        <label className="field">
          <span>Username</span>
          <input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="e.g. alice"
            autoFocus
          />
        </label>

        {isSignup && (
          <label className="field">
            <span>Email</span>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="alice@example.com"
            />
          </label>
        )}

        <label className="field">
          <span>Password</span>
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="••••••••"
          />
        </label>

        {error && <p className="error">{error}</p>}

        <button type="submit" className="btn btn-primary" disabled={loading}>
          {loading ? 'Please wait...' : isSignup ? 'Sign up' : 'Sign in'}
        </button>

        <div className="hint">
          <button
            type="button"
            className="hint-user"
            onClick={() => { setIsSignup(!isSignup); setError('') }}
          >
            {isSignup ? 'Already have an account? Sign in' : "Don't have an account? Sign up"}
          </button>
        </div>
      </form>
    </div>
  )
}
