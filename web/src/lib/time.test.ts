import { test } from "node:test";
import assert from "node:assert/strict";
import { displayedAgeS, elapsedMs, formatAge, isDisconnected, trustOf } from "./time.ts";

test("age is the server's age plus the time that passed here", () => {
  assert.equal(displayedAgeS(0.4, 1500), 1.9);
  assert.equal(displayedAgeS(null, 1500), null);
});

test("elapsed uses performance.now, but a stopped clock (laptop sleep) cannot hide the time", () => {
  assert.equal(elapsedMs(1000, 5000, 1300, 5300), 300);
  // performance.now barely moved, the wall clock jumped 10 minutes
  assert.equal(elapsedMs(1000, 5000, 1100, 5000 + 600_000), 600_000);
  // the wall clock was set backwards: ignored
  assert.equal(elapsedMs(1000, 5000, 1300, 4000), 300);
});

test("no snapshot for more than 2 s means disconnected", () => {
  assert.equal(isDisconnected(2000), false);
  assert.equal(isDisconnected(2001), true);
});

test("only a connected, LIVE, fresh value is trusted", () => {
  assert.equal(trustOf("LIVE", true, 0.5, 2), "live");
  assert.equal(trustOf("LIVE", true, 2.1, 2), "untrusted");   // the page's own age check
  assert.equal(trustOf("LIVE", false, 0.5, 2), "untrusted");  // disconnected
  assert.equal(trustOf("LIVE", true, null, 2), "untrusted");
  for (const state of ["BEHIND", "FROZEN", "SILENT", "NO_DATA"]) {
    assert.equal(trustOf(state, true, 0.1, 2), "untrusted", state);
  }
});

test("ages read plainly", () => {
  assert.equal(formatAge(0.44), "0.4 s");
  assert.equal(formatAge(41.2), "41 s");
  assert.equal(formatAge(4309.8), "71 min 50 s");
  assert.equal(formatAge(null), "no data yet");
});

test("the page's own age limit is the stricter of behind and silent", async () => {
  const { stalenessLimitS } = await import("./time.ts");
  assert.equal(stalenessLimitS({ behind_s: 2, silent_s: 1 }), 1);   // imu
  assert.equal(stalenessLimitS({ behind_s: 2, silent_s: 3 }), 2);   // gps, battery
});
