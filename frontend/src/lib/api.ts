import type { Alarm, AlarmEvent, AuditEntry, Esd, Fault, Loop, TagInfo, Trend } from "../types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** FastAPI reports validation problems as a list and everything else as a string. */
function errorText(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item: { loc?: unknown[]; msg?: string }) => `${item.loc?.at(-1) ?? "input"}: ${item.msg}`)
      .join("; ");
  }
  return null;
}

async function request<T>(method: string, path: string, body?: object): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "The station did not answer. Check that the backend is running.");
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const text = errorText((payload as { detail?: unknown } | null)?.detail);
    throw new ApiError(response.status, text ?? `Request failed with status ${response.status}`);
  }
  return payload as T;
}

const alarmPath = (id: string, action: string) =>
  `/api/alarms/${encodeURIComponent(id)}/${action}`;

export const trendQuery = (tags: string[], window: string) =>
  new URLSearchParams([...tags.map((tag) => ["tag", tag]), ["window", window]]).toString();

export const api = {
  tags: () => request<TagInfo[]>("GET", "/api/tags"),
  loops: () => request<Loop[]>("GET", "/api/loops"),
  writeTag: (name: string, value: number, operator: string) =>
    request("POST", `/api/tags/${name}/write`, { value, operator }),

  tripEsd: (operator: string) => request<Esd>("POST", "/api/esd/trip", { operator }),
  resetEsd: (operator: string) => request<Esd>("POST", "/api/esd/reset", { operator }),

  acknowledge: (id: string, operator: string, note: string) =>
    request<Alarm>("POST", alarmPath(id, "ack"), { operator, note }),
  acknowledgeAll: (operator: string) =>
    request<{ acknowledged: string[] }>("POST", "/api/alarms/ack-all", { operator }),
  shelve: (id: string, operator: string, duration_s: number, note: string) =>
    request<Alarm>("POST", alarmPath(id, "shelve"), { operator, duration_s, note }),
  unshelve: (id: string, operator: string) =>
    request<Alarm>("POST", alarmPath(id, "unshelve"), { operator }),
  configureAlarm: (
    id: string,
    operator: string,
    changes: { setpoint?: number; deadband?: number; on_delay?: number },
  ) => request<Alarm>("PATCH", alarmPath(id, "config"), { operator, ...changes }),
  alarmEvents: () => request<AlarmEvent[]>("GET", "/api/alarms/events?limit=200"),

  trend: (tags: string[], window: string) =>
    request<Trend>("GET", `/api/historian/trend?${trendQuery(tags, window)}`),
  audit: () => request<AuditEntry[]>("GET", "/api/historian/audit?limit=200"),

  injectFault: (type: string, operator: string, severity: number, target?: string) =>
    request<Fault[]>("POST", `/api/faults/${type}`, { operator, severity, target }),
  clearFault: (type: string, operator: string) =>
    request<Fault[]>("DELETE", `/api/faults/${type}?operator=${encodeURIComponent(operator)}`),
};
