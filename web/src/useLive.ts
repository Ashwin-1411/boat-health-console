import { useEffect, useRef, useState } from "react";
import { call, type Snapshot } from "./api.ts";

export type Received = { snapshot: Snapshot; perf: number; wall: number };
export type Link = "connecting" | "open" | "closed";

const BACKOFF_MS = [500, 1000, 2000, 4000, 5000];

/**
 * The live connection. Each snapshot is stamped with performance.now() (and the wall
 * clock, see lib/time.ts) at the moment it arrives. Everything on the page computes
 * "how old is this" from that stamp, never from comparing browser and server clocks.
 *
 * If the socket closes, it reconnects with backoff. If it was closed because the login
 * ended, onLoggedOut is called so the page can show the login screen.
 */
export function useLive(active: boolean, onLoggedOut: () => void) {
  const [received, setReceived] = useState<Received | null>(null);
  const [link, setLink] = useState<Link>("connecting");
  const [attempt, setAttempt] = useState(0);
  const loggedOut = useRef(onLoggedOut);
  loggedOut.current = onLoggedOut;

  useEffect(() => {
    if (!active) return;
    let stopped = false;
    let socket: WebSocket | null = null;
    let timer: number | undefined;
    let tries = 0;

    const connect = () => {
      setLink("connecting");
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${scheme}://${location.host}/live`);
      let gotSnapshot = false;
      socket.onmessage = (event) => {
        gotSnapshot = true;
        tries = 0;
        setAttempt(0);
        setLink("open");
        setReceived({ snapshot: JSON.parse(event.data), perf: performance.now(), wall: Date.now() });
      };
      socket.onclose = async () => {
        if (stopped) return;
        setLink("closed");
        if (!gotSnapshot) {
          // Refused before any data: is it because we are no longer logged in?
          try { await call("GET", "/auth/me"); }
          catch (e: any) { if (e.status === 401) { loggedOut.current(); return; } }
        }
        const wait = BACKOFF_MS[Math.min(tries, BACKOFF_MS.length - 1)];
        tries += 1;
        setAttempt(tries);
        timer = window.setTimeout(connect, wait);
      };
    };
    connect();
    return () => { stopped = true; window.clearTimeout(timer); socket?.close(); };
  }, [active]);

  return { received, link, attempt };
}

/** A clock that makes the page redraw every `ms`, so ages tick up. */
export function useNow(ms: number) {
  const [now, setNow] = useState({ perf: performance.now(), wall: Date.now() });
  useEffect(() => {
    const id = window.setInterval(() => setNow({ perf: performance.now(), wall: Date.now() }), ms);
    return () => window.clearInterval(id);
  }, [ms]);
  return now;
}
