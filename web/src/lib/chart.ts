// Turns history points into SVG path text. No library, no DOM.
//
// Rules from the spec:
//  - the x axis is recorded_at
//  - a gap in the data is a gap on the chart: the line is never joined across it
//  - late readings are drawn differently (dashed)

export type Point = { t: number; lo: number; hi: number; late: boolean };
// t: recorded_at in ms. For gps and battery lo == hi. For imu buckets lo and hi are the min and max.

export type Piece = { d: string; late: boolean };

export type Built = {
  lines: Piece[];        // the value line (or the middle of a band)
  bands: Piece[];        // imu only: filled min..max
  dots: { x: number; y: number; late: boolean }[]; // a lone point has no line, so it gets a dot
  yMin: number;
  yMax: number;
};

export type Options = {
  width: number;
  height: number;
  windowStartMs: number;   // x = 0
  windowEndMs: number;     // x = width
  maxGapMs: number;        // points further apart than this are not joined
  yMin?: number;           // fixed axis, if the sensor has a natural one
  yMax?: number;
};

const f = (n: number) => n.toFixed(1);

export function build(points: Point[], o: Options): Built {
  const inWindow = points.filter((p) => p.t >= o.windowStartMs && p.t <= o.windowEndMs);
  let yMin = o.yMin ?? Math.min(...inWindow.map((p) => p.lo));
  let yMax = o.yMax ?? Math.max(...inWindow.map((p) => p.hi));
  if (!isFinite(yMin) || !isFinite(yMax)) { yMin = 0; yMax = 1; }
  if (yMax - yMin < 1e-9) { yMin -= 0.5; yMax += 0.5; }
  const pad = o.yMin === undefined ? (yMax - yMin) * 0.1 : 0;
  yMin -= pad; yMax += pad;

  const x = (t: number) => ((t - o.windowStartMs) / (o.windowEndMs - o.windowStartMs)) * o.width;
  const y = (v: number) => o.height - ((v - yMin) / (yMax - yMin)) * o.height;

  // 1. cut the points into runs at every gap
  const runs: Point[][] = [];
  for (const p of inWindow) {
    const run = runs[runs.length - 1];
    if (run && p.t - run[run.length - 1].t <= o.maxGapMs) run.push(p);
    else runs.push([p]);
  }

  const lines: Piece[] = [];
  const bands: Piece[] = [];
  const dots: Built["dots"] = [];
  for (const run of runs) {
    // 2. cut each run again where late changes, so late stretches can be dashed
    const pieces: Point[][] = [];
    for (const p of run) {
      const last = pieces[pieces.length - 1];
      if (last && last[last.length - 1].late === p.late) last.push(p);
      else if (last) pieces.push([last[last.length - 1], p]); // the joint point belongs to both
      else pieces.push([p]);
    }
    for (const piece of pieces) {
      const late = piece[piece.length - 1].late;
      if (piece.length === 1) {
        dots.push({ x: x(piece[0].t), y: y((piece[0].lo + piece[0].hi) / 2), late: piece[0].late });
        continue;
      }
      const mid = (p: Point) => (p.lo + p.hi) / 2;
      lines.push({ late, d: piece.map((p, i) => `${i ? "L" : "M"}${f(x(p.t))} ${f(y(mid(p)))}`).join(" ") });
      if (piece.some((p) => p.hi > p.lo)) {
        const top = piece.map((p, i) => `${i ? "L" : "M"}${f(x(p.t))} ${f(y(p.hi))}`);
        const bottom = [...piece].reverse().map((p) => `L${f(x(p.t))} ${f(y(p.lo))}`);
        bands.push({ late, d: `${top.join(" ")} ${bottom.join(" ")} Z` });
      }
    }
  }
  return { lines, bands, dots, yMin, yMax };
}
