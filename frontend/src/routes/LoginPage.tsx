import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useLogin, useRegister } from '../api/auth'
import '../styles/pages.css'

export default function LoginPage() {
  const [isLogin, setIsLogin] = useState(true)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const navigate = useNavigate()

  const login = useLogin()
  const register = useRegister()
  const active = isLogin ? login : register

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    active.mutate({ email, password }, {
      onSuccess: () => navigate('/generate', { replace: true }),
    })
  }

  return (
    <main className="login-canvas">
      <div className="login-card">
        <div className="login-mark" aria-hidden>C</div>
        <h1>{isLogin ? 'Welcome back' : 'Create your account'}</h1>
        <p className="login-sub">
          {isLogin
            ? 'Log in to your Autonomous Career Advisor workspace.'
            : 'Get a skill gap analysis and a verified learning path.'}
        </p>
        <form className="login-form" onSubmit={handleSubmit}>
          <input
            type="email"
            placeholder="Email"
            aria-label="Email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
            className="input-field"
          />
          <div className="pw-field">
            <input
              type={showPassword ? 'text' : 'password'}
              placeholder="Password"
              aria-label="Password"
              autoComplete={isLogin ? 'current-password' : 'new-password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              className="input-field"
            />
            <button
              type="button"
              className="pw-toggle"
              aria-label="Show password"
              aria-pressed={showPassword}
              onClick={() => setShowPassword(!showPassword)}
            >
              {showPassword ? 'Hide' : 'Show'}
            </button>
          </div>
          {active.isError && <div className="error-box" role="alert">{active.error.message}</div>}
          <button type="submit" className="primary-button" disabled={active.isPending}>
            {isLogin ? 'Login' : 'Register'}
          </button>
        </form>
        <p className="login-switch">
          {isLogin ? "Don't have an account?" : 'Already have an account?'}{' '}
          <button type="button" className="link-button" onClick={() => setIsLogin(!isLogin)}>
            {isLogin ? 'Register here' : 'Login here'}
          </button>
        </p>
      </div>
    </main>
  )
}
