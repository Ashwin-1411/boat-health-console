import type { ReactNode } from "react";
import type { Sensor } from "../api.ts";
import { displayedAgeS, formatAge, stalenessLimitS, trustOf } from "../lib/time.ts";
import { StateBadge } from "./StateBadge.tsx";

const TITLES = { gps: "GPS", battery: "Battery", imu: "IMU (motion)" } as const;

// The one value shown big on each card. The rest are listed small.
const MAIN_FIELD = { gps: "speed_mps", battery: "soc_pct", imu: "az" } as const;
const LABELS: Record<string, string> = {
  lat: "Latitude", lon: "Longitude", speed_mps: "Speed", heading_deg: "Heading",
  soc_pct: "Charge", voltage: "Voltage", ax: "Accel X", ay: "Accel Y", az: "Accel Z",
  gx: "Gyro X", gy: "Gyro Y", gz: "Gyro Z",
};
const DIGITS: Record<string, number> = { lat: 5, lon: 5, voltage: 2 };

function show(sensor: Sensor, field: string): string {
  const v = sensor.values?.[field];
  if (v === undefined) return "—";
  return v.toFixed(DIGITS[field] ?? 1);
}

function caption(sensor: Sensor, age: number | null): string {
  if (sensor.values === null) return "No value has been received yet.";
  if (sensor.state === "FROZEN") {
    return `Readings keep arriving but the value has not changed for ${formatAge(sensor.unchanged_for_s)}. Not live.`;
  }
  return `Last known value, ${formatAge(age)} old. Not live.`;
}

export function SensorCard({ sensor, elapsedMs, connected, chart }: {
  sensor: Sensor; elapsedMs: number; connected: boolean; chart: ReactNode;
}) {
  const age = displayedAgeS(sensor.age_s, elapsedMs);
  const trust = trustOf(sensor.state, connected, age, stalenessLimitS(sensor.limits));
  // The server said LIVE but the age we would show is already over the limit: do not say Live.
  const badge = sensor.state === "LIVE" && trust === "untrusted" ? "OLD" : sensor.state;
  const main = MAIN_FIELD[sensor.id];
  const others = Object.keys(sensor.values ?? {}).filter((f) => f !== main);
  const unchanged = sensor.unchanged_for_s ?? 0;
  const share = Math.min(unchanged / sensor.limits.frozen_s, 1);

  return (
    <section className={`card ${trust === "live" ? "" : "untrusted"}`} aria-label={TITLES[sensor.id]}>
      <header>
        <h2>{TITLES[sensor.id]}</h2>
        <StateBadge state={badge} />
      </header>

      {/* The value. Anything not trusted is struck through and labelled, never styled like live. */}
      <div className={`value ${trust === "live" ? "" : "stale"}`}>
        <span className="big">{show(sensor, main)}</span>
        <span className="unit">{sensor.units[main] ?? ""}</span>
        <span className="field">{LABELS[main]}</span>
      </div>
      {trust === "untrusted" && (
        <p className="caption">
          {caption(sensor, age)}
        </p>
      )}

      <dl className={`others ${trust === "live" ? "" : "stale"}`}>
        {others.map((f) => (
          <div key={f}><dt>{LABELS[f]}</dt><dd>{show(sensor, f)} {sensor.units[f]}</dd></div>
        ))}
      </dl>

      <p className="age">Newest reading: <strong>{formatAge(age)}</strong> old</p>
      <p className="reason">{sensor.reason}</p>

      <div className="unchanged">
        <span>Unchanged for {formatAge(unchanged)} of {formatAge(sensor.limits.frozen_s)} allowed</span>
        <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={sensor.limits.frozen_s}
             aria-valuenow={Math.min(unchanged, sensor.limits.frozen_s)} aria-label="Time without change">
          <div className={`meter-fill ${share >= 1 ? "full" : ""}`} style={{ width: `${share * 100}%` }} />
        </div>
      </div>

      {chart}
    </section>
  );
}
