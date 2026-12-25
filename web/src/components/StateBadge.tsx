import type { State } from "../api.ts";

// Every state has its own icon AND its own word, so colour is never the only signal.
const LOOK: Record<State | "OLD", { word: string; cls: string; icon: string }> = {
  LIVE:    { word: "Live",    cls: "s-live",   icon: "M4 12l5 5L20 6" },
  BEHIND:  { word: "Behind",  cls: "s-behind", icon: "M12 7v5l3 3M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z" },
  FROZEN:  { word: "Frozen",  cls: "s-frozen", icon: "M12 3v18M4.2 7.5l15.6 9M4.2 16.5l15.6-9" },
  SILENT:  { word: "Silent",  cls: "s-silent", icon: "M5 5l14 14M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z" },
  NO_DATA: { word: "No data", cls: "s-nodata", icon: "M6 12h12" },
  // the page's own verdict: the server said LIVE but the age shown here is already too old
  OLD:     { word: "Old data", cls: "s-behind", icon: "M12 7v5l3 3M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z" },
};

export function StateBadge({ state }: { state: State | "OLD" }) {
  const look = LOOK[state];
  return (
    <span className={`badge ${look.cls}`}>
      <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
        <path d={look.icon} fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      {look.word}
    </span>
  );
}
