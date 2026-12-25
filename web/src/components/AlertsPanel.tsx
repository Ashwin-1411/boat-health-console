import { useCallback, useEffect, useState } from "react";
import { ApiFailure, call, type Alert, type User } from "../api.ts";
import { clock, secondsBetween } from "../lib/format.ts";
import { formatAge } from "../lib/time.ts";

const KIND = { silent: "Silent", frozen: "Frozen", stale_burst: "Late burst" } as const;

function what(a: Alert): string {
  if (a.kind === "stale_burst") {
    const d = a.details as { count?: number; covers_from?: string; covers_to?: string };
    return d.count ? `${d.count} old readings arrived together (recorded ${clock(d.covers_from ?? null)} to ${clock(d.covers_to ?? null)})` : "Old readings arrived in a burst";
  }
  return `${KIND[a.kind]} ${a.sensor}`;
}

export function AlertsPanel({ user, open, serverTime, elapsedMs }: {
  user: User; open: Alert[] | null; serverTime: string; elapsedMs: number;
}) {
  const [past, setPast] = useState<Alert[] | null>(null);
  const [pastError, setPastError] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const isOperator = user.role === "operator";

  const loadPast = useCallback(async () => {
    try {
      setPast((await call<{ alerts: Alert[] }>("GET", "/alerts?status=past")).alerts);
      setPastError(false);
    } catch { setPastError(true); }
  }, []);
  useEffect(() => {
    loadPast();
    const id = window.setInterval(loadPast, 3000);
    return () => window.clearInterval(id);
  }, [loadPast]);

  async function acknowledge(a: Alert) {
    setMessage(null);
    try {
      await call("POST", `/alerts/${a.id}/acknowledge`, {});
      loadPast();
    } catch (e) {
      setMessage(e instanceof ApiFailure ? e.message : "Could not acknowledge.");
      loadPast();
    }
  }

  const row = (a: Alert) => (
    <li key={a.id} className={`alert-row ${a.status === "open" ? "alert-open" : ""}`}>
      <div>
        <strong>{what(a)}</strong>
        {a.is_demo && <> <span className="tag">demo</span></>}
        <div className="muted">
          {a.status === "open"
            ? `Open since ${clock(a.opened_at)} (${formatAge(secondsBetween(a.opened_at, serverTime) + elapsedMs / 1000)})`
            : `${clock(a.opened_at)} to ${clock(a.resolved_at)}, lasted ${formatAge(secondsBetween(a.opened_at, a.resolved_at!))}`}
          {a.acknowledged_by && <> · Acknowledged by <strong>{a.acknowledged_by}</strong> at {clock(a.acknowledged_at)}</>}
        </div>
      </div>
      {!a.acknowledged_by && (
        <button type="button" disabled={!isOperator} onClick={() => acknowledge(a)}
                title={isOperator ? undefined : "Only operators can acknowledge alerts"}>
          Acknowledge{!isOperator && " (operators only)"}
        </button>
      )}
    </li>
  );

  return (
    <section className="panel" aria-label="Alerts">
      <h2>Alerts</h2>
      {message && <p role="alert" className="error">{message}</p>}
      <h3>Open now</h3>
      {open === null
        ? <p className="caption">Open alerts cannot be read right now. Do not assume there are none.</p>
        : open.length === 0 ? <p className="muted">No open alerts.</p> : <ul className="alert-list">{open.map(row)}</ul>}
      <h3>Past</h3>
      {pastError && <p className="caption">Could not refresh past alerts. This list may be out of date.</p>}
      {past === null ? <p className="muted">Loading…</p>
        : past.length === 0 ? <p className="muted">No past alerts.</p> : <ul className="alert-list">{past.map(row)}</ul>}
    </section>
  );
}
