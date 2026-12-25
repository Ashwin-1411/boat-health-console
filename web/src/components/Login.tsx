import { useState, type FormEvent } from "react";
import { ApiFailure, call, type User } from "../api.ts";

// Development accounts from api/sql/002_seed.sql. Shown on purpose so a reviewer can log in.
const DEMO_ACCOUNTS = [
  { username: "operator", password: "operator123", what: "can acknowledge alerts and start or stop faults" },
  { username: "viewer", password: "viewer123", what: "read only" },
];

export function Login({ onLoggedIn }: { onLoggedIn: (user: User) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await call<{ user: User }>("POST", "/auth/login", { username, password });
      onLoggedIn(result.user);
    } catch (e) {
      setError(e instanceof ApiFailure ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <h1>Boat health console</h1>
      <p className="muted">Sign in to see whether the boat's sensors can be trusted right now.</p>
      <form onSubmit={submit}>
        <label>Username
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus required />
        </label>
        <label>Password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
        </label>
        {error && <p role="alert" className="error">{error}</p>}
        <button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>

      <section className="demo" aria-label="Demo accounts">
        <h2><span className="tag">demo</span> Demo accounts</h2>
        <p className="muted">For local testing only. Pick one to fill in the form.</p>
        <ul>
          {DEMO_ACCOUNTS.map((a) => (
            <li key={a.username}>
              <button type="button" className="link" onClick={() => { setUsername(a.username); setPassword(a.password); }}>
                <strong>{a.username}</strong> / {a.password}
              </button>
              <span className="muted"> {a.what}</span>
            </li>
          ))}
        </ul>
      </section>
    </main>
  );
}
