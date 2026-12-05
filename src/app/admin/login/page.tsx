'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { adminApi } from '../../../lib/admin-api';

export default function AdminLoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState('owner@dessertgroove.local');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      await adminApi.login(email, password);
      const next = new URLSearchParams(window.location.search).get('next');
      router.replace(next && next.startsWith('/admin') ? next : '/admin');
    } catch (nextError) {
      setError(nextError instanceof Error ? nextError.message : 'Could not sign in');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="admin-login-page">
      <div className="admin-login-card">
        <span className="admin-eyebrow">Owner access</span>
        <h1>Dessert Groove</h1>
        <p>Sign in to manage the live catalogue, orders, and agent approvals.</p>
        <form className="admin-login-form" onSubmit={submit}>
          <label className="admin-field">
            Email
            <input
              className="admin-input"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="username"
              required
            />
          </label>
          <label className="admin-field">
            Password
            <input
              className="admin-input"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="current-password"
              required
            />
          </label>
          {error && <div className="admin-error">{error}</div>}
          <button className="admin-btn gold" type="submit" disabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
        <p className="admin-muted" style={{ marginTop: 18, marginBottom: 0 }}>
          Development credentials come from <code>backend/.env</code> or the defaults in
          <code> backend/app/core/config.py</code>. Change them before deployment.
        </p>
      </div>
    </div>
  );
}
