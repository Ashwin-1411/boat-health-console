import { test } from "node:test";
import assert from "node:assert/strict";
import { build, type Point } from "./chart.ts";

const o = { width: 600, height: 100, windowStartMs: 0, windowEndMs: 60_000, maxGapMs: 2500 };
const p = (sec: number, v: number, late = false): Point => ({ t: sec * 1000, lo: v, hi: v, late });

test("x is recorded time: 30 s into a 60 s window is the middle", () => {
  const b = build([p(30, 1), p(31, 1)], o);
  assert.match(b.lines[0].d, /^M300\.0 /);
});

test("a gap is never joined: two runs, two separate paths", () => {
  const b = build([p(1, 1), p(2, 2), p(3, 3), /* silent for 10 s */ p(13, 2), p(14, 1)], o);
  assert.equal(b.lines.length, 2);
  assert.equal((b.lines[0].d.match(/L/g) ?? []).length, 2);
  assert.equal((b.lines[1].d.match(/M/g) ?? []).length, 1);
});

test("points just under the gap limit are joined, just over are not", () => {
  assert.equal(build([p(1, 1), p(3.4, 2)], o).lines.length, 1);
  assert.equal(build([p(1, 1), p(3.6, 2)], o).lines.length, 0); // two lone points, drawn as dots
  assert.equal(build([p(1, 1), p(3.6, 2)], o).dots.length, 2);
});

test("late stretches are their own dashed pieces", () => {
  const b = build([p(1, 1), p(2, 1), p(3, 1, true), p(4, 1, true), p(5, 1)], o);
  assert.deepEqual(b.lines.map((l) => l.late), [false, true, false]);
});

test("readings outside the window are not drawn", () => {
  const b = build([p(-5, 1), p(1, 1), p(2, 1), p(70, 1)], o);
  assert.equal(b.lines.length, 1);
  assert.equal((b.lines[0].d.match(/L/g) ?? []).length, 1);
});

test("a flat line still gets a visible axis, and no data does not crash", () => {
  const flat = build([p(1, 5), p(2, 5)], o);
  assert.ok(flat.yMax > flat.yMin);
  const none = build([], o);
  assert.deepEqual([none.lines.length, none.dots.length], [0, 0]);
});

test("imu buckets draw a min..max band", () => {
  const b = build([{ t: 1000, lo: -1, hi: 1, late: false }, { t: 1200, lo: -2, hi: 0, late: false }], o);
  assert.equal(b.bands.length, 1);
  assert.ok(b.bands[0].d.endsWith("Z"));
});
