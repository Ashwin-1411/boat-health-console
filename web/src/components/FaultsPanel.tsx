import { useState } from "react";
import { ApiFailure, call, type Faults, type User } from "../api.ts";

const SENSORS = ["gps", "battery", "imu"] as const;

export function FaultsPanel({ user, faults }: { user: User; faults: Faults | null }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const isOperator = user.role === "operator";
  const canClick = isOperator && faults !== null && !busy;

  async function send(fault: string, action: "start" | "stop", sensor?: string) {
    setBusy(true);
    setMessage(null);
    try {
      await call("POST", "/simulator/faults", sensor ? { fault, action, sensor } : { fault, action });
    } catch (e) {
      setMessage(e instanceof ApiFailure ? e.message : "The request failed.");
    } finally {
      setBusy(false);
    }
  }

  function toggle(label: string, on: boolean | undefined, fault: string, sensor?: string) {
    return (
      <button type="button" disabled={!canClick} aria-pressed={on === true}
              className={on ? "fault-on" : ""}
              onClick={() => send(fault, on ? "stop" : "start", sensor)}
              title={isOperator ? undefined : "Only operators can change faults"}>
        {label}: {on === undefined ? "unknown" : on ? "ON (stop)" : "off (start)"}
      </button>
    );
  }

  return (
    <section className="panel" aria-label="Fault injection">
      <h2>Simulated faults</h2>
      {!isOperator && <p className="muted">Viewers can see which faults are on. Only operators can change them.</p>}
      {faults === null && <p className="caption">Fault status is unknown: the simulator cannot be reached.</p>}
      {message && <p role="alert" className="error">{message}</p>}
      <table className="faults">
        <thead><tr><th scope="col">Fault</th>{SENSORS.map((s) => <th scope="col" key={s}>{s}</th>)}</tr></thead>
        <tbody>
          {(["silent", "frozen"] as const).map((f) => (
            <tr key={f}>
              <th scope="row">{f}</th>
              {SENSORS.map((s) => <td key={s}>{toggle(f, faults?.[f]?.[s], f, s)}</td>)}
            </tr>
          ))}
          <tr>
            <th scope="row">link drop</th>
            <td colSpan={3}>{toggle("link drop (all sensors)", faults?.link_drop, "link_drop")}</td>
          </tr>
        </tbody>
      </table>
    </section>
  );
}
