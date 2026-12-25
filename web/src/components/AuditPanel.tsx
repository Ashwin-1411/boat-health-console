import { useEffect, useState } from "react";
import { call, type AuditEntry, type User } from "../api.ts";
import { clock } from "../lib/format.ts";

export function AuditPanel({ user }: { user: User }) {
  const [entries, setEntries] = useState<AuditEntry[] | null>(null);
  const [failed, setFailed] = useState(false);
  const isOperator = user.role === "operator";

  useEffect(() => {
    if (!isOperator) return;   // the server would refuse anyway
    const load = async () => {
      try { setEntries((await call<{ entries: AuditEntry[] }>("GET", "/audit?limit=30")).entries); setFailed(false); }
      catch { setFailed(true); }
    };
    load();
    const id = window.setInterval(load, 3000);
    return () => window.clearInterval(id);
  }, [isOperator]);

  return (
    <section className="panel" aria-label="Audit log">
      <h2>Audit log</h2>
      {!isOperator ? <p className="muted">The audit log is for operators.</p> : (
        <>
          {failed && <p className="caption">Could not refresh the audit log. This list may be out of date.</p>}
          {entries === null ? <p className="muted">Loading…</p> : (
            <div className="scroll">
              <table className="audit">
                <thead><tr><th scope="col">Time</th><th scope="col">Who</th><th scope="col">Action</th><th scope="col">Target</th><th scope="col">Result</th></tr></thead>
                <tbody>
                  {entries.map((e) => (
                    <tr key={e.id} className={e.outcome === "refused" || e.outcome === "failed" ? "audit-bad" : ""}>
                      <td>{clock(e.at)}</td><td>{e.actor}</td><td>{e.action}</td><td>{e.target ?? "—"}</td><td>{e.outcome}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}
