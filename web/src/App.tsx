import { useEffect, useState } from "react";
import { ApiFailure, call, type User } from "./api.ts";
import { AlertsPanel } from "./components/AlertsPanel.tsx";
import { AuditPanel } from "./components/AuditPanel.tsx";
import { Chart } from "./components/Chart.tsx";
import { FaultsPanel } from "./components/FaultsPanel.tsx";
import { Cover } from "./components/Cover.tsx";
import { Login } from "./components/Login.tsx";
import { SensorCard } from "./components/SensorCard.tsx";
import { elapsedMs, isDisconnected } from "./lib/time.ts";
import { outcomeOfFailure, sameUser } from "./lib/session.ts";
import { useLive, useNow } from "./useLive.ts";

const RETRY_MS = 2000;       // while the server cannot say who we are
const RECHECK_MS = 5000;     // is the cookie still the same user? (another tab may have changed it)

export function App() {
  const [user, setUser] = useState<User | null | "checking" | "unreachable">("checking");

  // Already logged in (cookie)? Ask the server, never remember a role here.
  useEffect(() => {
    if (user !== "checking" && user !== "unreachable") return;
    let timer: number | undefined;
    const ask = () => call<User>("GET", "/auth/me").then(setUser).catch((e) => {
      const status = e instanceof ApiFailure ? e.status : 0;
      if (outcomeOfFailure(status) === "logged-out") setUser(null);
      else { setUser("unreachable"); timer = window.setTimeout(ask, RETRY_MS); }
    });
    ask();
    return () => window.clearTimeout(timer);
  }, [user === "checking" || user === "unreachable"]);

  if (user === "checking") return <p className="muted center">Loading…</p>;
  if (user === "unreachable") {
    return <p className="center" role="status">The server cannot say who you are right now. Retrying… You are not signed out.</p>;
  }
  if (user === null) return <Login onLoggedIn={setUser} />;
  return <Console user={user} onUser={setUser} onLoggedOut={() => setUser(null)} />;
}

function Console({ user, onUser, onLoggedOut }: { user: User; onUser: (u: User) => void; onLoggedOut: () => void }) {
  const { received, link, attempt } = useLive(true, onLoggedOut);
  const now = useNow(100);

  // Two tabs share one cookie. If another tab signs in as someone else, this screen must follow,
  // or it would show operator buttons that the server (correctly) refuses.
  useEffect(() => {
    const id = window.setInterval(async () => {
      try {
        const server = await call<User>("GET", "/auth/me");
        if (!sameUser(user, server)) onUser(server);
      } catch (e) {
        if (e instanceof ApiFailure && outcomeOfFailure(e.status) === "logged-out") onLoggedOut();
      }
    }, RECHECK_MS);
    return () => window.clearInterval(id);
  }, [user, onUser, onLoggedOut]);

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
              <SensorCard key={s.id} sensor={s} elapsedMs={elapsed} connected={!disconnected}
                          chart={<Chart sensor={s.id} now={now} connected={!disconnected} />} />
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
