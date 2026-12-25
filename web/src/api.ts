// Types for what the API sends, and the few fetch helpers. Cookies are sent automatically.

export type State = "LIVE" | "BEHIND" | "FROZEN" | "SILENT" | "NO_DATA";

export type Sensor = {
  id: "gps" | "battery" | "imu";
  state: State;
  reason: string;
  values: Record<string, number> | null;
  units: Record<string, string>;
  recorded_at: string | null;
  received_at: string | null;
  age_s: number | null;
  unchanged_for_s: number | null;
  limits: { silent_s: number; behind_s: number; frozen_s: number; silent_why: string; frozen_why: string };
};

export type Alert = {
  id: number;
  kind: "silent" | "frozen" | "stale_burst";
  sensor: string | null;
  status: "open" | "resolved";
  opened_at: string;
  resolved_at: string | null;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  details: Record<string, unknown>;
  is_demo: boolean;
};

export type Faults = {
  silent: Record<string, boolean>;
  frozen: Record<string, boolean>;
  link_drop: boolean;
};

export type Snapshot = {
  server_time: string;
  sensors: Sensor[];
  alerts: Alert[] | null;   // null: the server could not read them
  faults: Faults | null;    // null: the simulator could not be asked
};

export type User = { username: string; role: "viewer" | "operator" };

export type AuditEntry = {
  id: number; at: string; actor: string; action: string;
  target: string | null; outcome: string; details: Record<string, unknown>;
};

export type HistoryPoint = {
  t: string; late: boolean;
  values?: Record<string, number>;
  min?: Record<string, number>; max?: Record<string, number>;
};
export type History = { sensor: string; to: string; bucket_s: number | null; points: HistoryPoint[] };

export class ApiFailure extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
    });
  } catch {
    throw new ApiFailure(0, "network", "Cannot reach the server.");
  }
  const text = await response.text();
  let data: any = null;
  try { data = text ? JSON.parse(text) : null; } catch { /* not JSON, for example an nginx error page */ }
  if (!response.ok) {
    const e = data?.error;
    throw new ApiFailure(response.status, e?.code ?? "error", e?.message ?? `The server answered ${response.status}.`);
  }
  return data as T;
}
