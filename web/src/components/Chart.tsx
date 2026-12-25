import { useEffect, useState } from "react";
import { call, type History, type HistoryPoint } from "../api.ts";
import { build, type Point } from "../lib/chart.ts";
import { elapsedMs, formatAge } from "../lib/time.ts";

const WINDOW_S = 60;
const W = 600, H = 120;
const REFRESH_MS = 1000;
const STALE_CHART_MS = 3000;   // if the chart has not refreshed for this long, say so

// What each chart shows. The x axis is always recorded_at.
const CHART = {
  gps:     { field: "speed_mps", label: "Speed (m/s)", maxGapMs: 2500 },   // 1 reading a second
  battery: { field: "soc_pct",   label: "Charge (%)",  maxGapMs: 2500 },
  imu:     { field: "az",        label: "Accel Z (g), min to max per 0.2 s", maxGapMs: 1000 }, // 0.2 s buckets
} as const;

function toPoints(sensor: keyof typeof CHART, points: HistoryPoint[]): Point[] {
  const field = CHART[sensor].field;
  return points.flatMap((p) => {
    const lo = p.min ? p.min[field] : p.values?.[field];
    const hi = p.max ? p.max[field] : p.values?.[field];
    return lo === undefined || hi === undefined ? [] : [{ t: Date.parse(p.t), lo, hi, late: p.late }];
  });
}

export function Chart({ sensor, now, connected }: {
  sensor: keyof typeof CHART; now: { perf: number; wall: number }; connected: boolean;
}) {
  const [got, setGot] = useState<{ history: History; perf: number; wall: number } | null>(null);

  useEffect(() => {
    let stopped = false;
    const load = async () => {
      try {
        const history = await call<History>("GET", `/sensors/${sensor}/history?seconds=${WINDOW_S}`);
        if (!stopped) setGot({ history, perf: performance.now(), wall: Date.now() });
      } catch { /* keep the last picture. It is marked as old below */ }
    };
    load();
    const id = window.setInterval(load, REFRESH_MS);
    return () => { stopped = true; window.clearInterval(id); };
  }, [sensor]);

  const spec = CHART[sensor];
  if (!got) return <p className="muted chart-note">Loading chart…</p>;

  // The right edge is "now" in the server's time: when the history was cut, plus time passed here.
  // So a sensor that stops leaves a growing empty stretch at the right. It never just freezes.
  const since = elapsedMs(got.perf, got.wall, now.perf, now.wall);
  const end = Date.parse(got.history.to) + since;
  const start = end - WINDOW_S * 1000;
  const built = build(toPoints(sensor, got.history.points), {
    width: W, height: H, windowStartMs: start, windowEndMs: end, maxGapMs: spec.maxGapMs,
  });
  const old = !connected || since > STALE_CHART_MS;
  const x = (sec: number) => (W * (WINDOW_S - sec)) / WINDOW_S;

  return (
    <figure className={`chart ${old ? "chart-old" : ""}`}>
      <figcaption>{spec.label}, last {WINDOW_S} s</figcaption>
      <svg viewBox={`0 0 ${W + 70} ${H + 32}`} role="img"
           aria-label={`${spec.label} over the last ${WINDOW_S} seconds. Gaps in the line are gaps in the data.`}>
        <g transform="translate(64 6)">
          <rect width={W} height={H} className="plot" />
          {[0, 30, 60].map((sec) => (
            <g key={sec}>
              <line x1={x(sec)} x2={x(sec)} y1={0} y2={H} className="grid" />
              <text x={x(sec)} y={H + 24} textAnchor={sec === 0 ? "end" : sec === 60 ? "start" : "middle"} className="tick">{sec === 0 ? "now" : `−${sec} s`}</text>
            </g>
          ))}
          <text x={-6} y={14} textAnchor="end" className="tick">{built.yMax.toFixed(1)}</text>
          <text x={-6} y={H} textAnchor="end" className="tick">{built.yMin.toFixed(1)}</text>
          {built.bands.map((b, i) => <path key={i} d={b.d} className={b.late ? "band band-late" : "band"} />)}
          {built.lines.map((l, i) => <path key={i} d={l.d} className={l.late ? "line line-late" : "line"} />)}
          {built.dots.map((d, i) => <circle key={i} cx={d.x} cy={d.y} r={2.5} className={d.late ? "dot dot-late" : "dot"} />)}
        </g>
      </svg>
      <p className="chart-note">
        {old
          ? `Chart is not updating: last refresh ${formatAge(since / 1000)} ago.`
          : built.lines.length + built.dots.length === 0
            ? "No readings in the last 60 s."
            : "Dashed = arrived late. A break in the line = no readings."}
      </p>
    </figure>
  );
}
