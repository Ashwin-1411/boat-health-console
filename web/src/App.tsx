import { useEffect, useState } from "react";
import { ApiFailure, call, type User } from "./api.ts";
import { Login } from "./components/Login.tsx";

export function App() {
  const [user, setUser] = useState<User | null | "checking">("checking");

  // Already logged in (cookie)? Ask the server, never remember a role here.
  useEffect(() => {
    call<User>("GET", "/auth/me").then(setUser).catch(() => setUser(null));
  }, []);

  async function logout() {
    try { await call("POST", "/auth/logout", {}); } catch (e) { if (!(e instanceof ApiFailure)) throw e; }
    setUser(null);
  }

  if (user === "checking") return <p className="muted center">Loading…</p>;
  if (user === null) return <Login onLoggedIn={setUser} />;

  return (
    <>
      <header className="top">
        <h1>Boat health console</h1>
        <span className="who">{user.username} <span className="tag">{user.role}</span></span>
        <button type="button" onClick={logout}>Sign out</button>
      </header>
      <main className="page">
        <p className="muted">Connecting…</p>
      </main>
    </>
  );
}
