import { useEffect, useState } from "react";
import { ApiFailure, call, type User } from "./api.ts";
import { Cover } from "./components/Cover.tsx";
import { FaultsPanel } from "./components/FaultsPanel.tsx";
import { Login } from "./components/Login.tsx";
import { AlertsPanel } from "./components/AlertsPanel.tsx";
import { AuditPanel } from "./components/AuditPanel.tsx";
import { Chart } from "./components/Chart.tsx";
import { SensorCard } from "./components/SensorCard.tsx";
import { elapsedMs, isDisconnected } from "./lib/time.ts";
import { useLive, useNow } from "./useLive.ts";

export function App() {
  const [user, setUser] = useState<User | null | "checking">("checking");

  // Already logged in (cookie)? Ask the server, never remember a role here.
  useEffect(() => {
    call<User>("GET", "/auth/me").then(setUser).catch(() => setUser(null));
  }, []);

  if (user === "checking") return <p className="muted center">Loading…</p>;
  if (user === null) return <Login onLoggedIn={setUser} />;
  return <Console user={user} onLoggedOut={() => setUser(null)} />;
}

function Console({ user, onLoggedOut }: { user: User; onLoggedOut: () => void }) {
  const { received, link, attempt } = useLive(true, onLoggedOut);
  const now = useNow(100);

  // How long since the last snapshot, on this machine's clocks only.
  const elapsed = received ? elapsedMs(received.perf, received.wall, now.perf, now.wall) : 0;
  const disconnected = received === null || isDisconnected(elapsed);

  async function logout() {
    try { await call("POST", "/auth/logout", {}); } catch (e) { if (!(e instanceof ApiFailure)) throw e; }
    onLoggedOut();
  }

  return (
    <>
      <header className="top">
        <h1>Boat health console</h1>
        <span className={`link ${disconnected ? "link-bad" : "link-ok"}`}>
          {disconnected ? "Not connected" : "Connected"}
        </span>
        <span className="who">{user.username} <span className="tag">{user.role}</span></span>
        <button type="button" onClick={logout}>Sign out</button>
      </header>
      <div className="stage">
        <main className={`page ${disconnected ? "greyed" : ""}`} inert={disconnected}>
          <section className="cards" aria-label="Sensors">
            {received?.snapshot.sensors.map((s) => (
              <SensorCard key={s.id} sensor={s} elapsedMs={elapsed} connected={!disconnected} chart={<Chart sensor={s.id} now={now} connected={!disconnected} />} />
            ))}
          </section>
          {received && (
            <div className="lower">
              <AlertsPanel user={user} open={received.snapshot.alerts} serverTime={received.snapshot.server_time} elapsedMs={elapsed} />
              <div className="stack">
                <FaultsPanel user={user} faults={received.snapshot.faults} />
                <AuditPanel user={user} />
              </div>
            </div>
          )}
        </main>
        {disconnected && (
          <Cover everConnected={received !== null} ageS={elapsed / 1000} attempt={link === "open" ? 0 : attempt} />
        )}
      </div>
    </>
  );
}
