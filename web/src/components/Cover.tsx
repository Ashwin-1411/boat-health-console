import { formatAge } from "../lib/time.ts";

/**
 * Covers the dashboard when snapshots stop. Everything under it is greyed and cannot be
 * clicked (the dashboard is `inert`), so a stale card can never be read as live.
 */
export function Cover({ everConnected, ageS, attempt }: { everConnected: boolean; ageS: number; attempt: number }) {
  if (!everConnected) {
    return (
      <div className="cover" role="status">
        <p className="cover-title">Connecting to the boat console…</p>
        <p>No values are shown until the first update arrives.</p>
      </div>
    );
  }
  return (
    <div className="cover" role="alert">
      <p className="cover-title">
        <svg viewBox="0 0 24 24" width="28" height="28" aria-hidden="true">
          <path d="M3 3l18 18M8.5 8.8a7 7 0 0 0-3 2.2M2 7a12 12 0 0 1 5-3M12 20h.01M5 14a10 10 0 0 1 4-2.5M16 11.5A10 10 0 0 1 19 14M15 5.1A12 12 0 0 1 22 7"
            fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
        </svg>
        Console disconnected
      </p>
      <p>Values are {formatAge(ageS)} old.</p>
      <p className="muted">Reconnecting{attempt > 0 ? ` (attempt ${attempt})` : ""}…</p>
    </div>
  );
}
