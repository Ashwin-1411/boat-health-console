// Everything about "how old is this number, as the person looking at it sees it".
//
// The page never compares the browser's clock with the server's. The server
// says "this value was N seconds old when I built this snapshot". The page adds
// the time that has passed here since the snapshot arrived.

export const DISCONNECT_AFTER_MS = 2000; // no snapshot for this long: cover the page

/**
 * Milliseconds since the snapshot arrived. performance.now() is the clock to use,
 * but it can stop while a laptop sleeps. So the wall clock is read too, and the
 * larger of the two wins: after a sleep the page then errs on the side of "old".
 */
export function elapsedMs(recvPerf: number, recvWall: number, nowPerf: number, nowWall: number): number {
  return Math.max(0, nowPerf - recvPerf, nowWall - recvWall);
}

/** Age to show: the age the server reported plus the time passed here. */
export function displayedAgeS(serverAgeS: number | null, elapsed: number): number | null {
  return serverAgeS === null ? null : serverAgeS + elapsed / 1000;
}

export function isDisconnected(elapsed: number): boolean {
  return elapsed > DISCONNECT_AFTER_MS;
}

export type Trust = "live" | "untrusted";

/**
 * Can the number on the card be shown as live? Only if the server says LIVE, AND the
 * page is connected, AND the age it would show is still under the BEHIND limit.
 * The last check means the page itself can never show an old value as live,
 * even for the moment before the next snapshot corrects it.
 */
export function trustOf(state: string, connected: boolean, ageS: number | null, behindLimitS: number): Trust {
  if (!connected || state !== "LIVE") return "untrusted";
  if (ageS === null || ageS > behindLimitS) return "untrusted";
  return "live";
}

export function formatAge(s: number | null): string {
  if (s === null) return "no data yet";
  if (s < 10) return `${s.toFixed(1)} s`;
  if (s < 120) return `${Math.round(s)} s`;
  if (s < 7200) return `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
  return `${(s / 3600).toFixed(1)} h`;
}

/**
 * The age at which this page stops calling a value live by itself: the stricter of the
 * BEHIND limit and the silent limit. (The imu goes silent after 1 s, so it must not read
 * "Live" at 2 s just because the BEHIND limit is 2 s.)
 */
export function stalenessLimitS(limits: { behind_s: number; silent_s: number }): number {
  return Math.min(limits.behind_s, limits.silent_s);
}
