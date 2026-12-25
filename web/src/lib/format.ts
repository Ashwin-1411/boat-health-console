/** Clock time of a server timestamp, shown in the viewer's time zone. */
export function clock(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleTimeString([], { hour12: false });
}

/** Seconds between two server timestamps. Both come from the server, so no browser clock is involved. */
export function secondsBetween(fromIso: string, toIso: string): number {
  return (Date.parse(toIso) - Date.parse(fromIso)) / 1000;
}
