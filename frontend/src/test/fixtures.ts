import { vi } from "vitest";
import type { Alarm, Loop, TagInfo } from "../types";
import { EMPTY_STATE, type StationState } from "../lib/stream";

export function makeAlarm(patch: Partial<Alarm> = {}): Alarm {
  const tag = patch.tag ?? "LINE_PRESSURE_KPA";
  const kind = patch.kind ?? "HIHI";
  return {
    id: `${tag}.${kind}`,
    tag,
    kind,
    priority: "critical",
    message: "Line pressure high-high",
    response: "Lower the setpoint.",
    setpoint: 850,
    deadband: 15,
    on_delay: 0.5,
    enabled: true,
    unit: "kPa",
    state: "NORMAL",
    value: 620,
    suppressed: false,
    active_since: null,
    cleared_at: null,
    acked_at: null,
    acked_by: null,
    ack_note: null,
    shelved_until: null,
    shelved_by: null,
    shelve_reason: null,
    ...patch,
  };
}

function tag(name: string, unit: string, lo: number, hi: number, kind: TagInfo["kind"] = "pv"): TagInfo {
  return { name, description: name, unit, lo, hi, decimals: 0, kind, writable: kind !== "pv" };
}

export const INFO: Record<string, TagInfo> = Object.fromEntries(
  [
    tag("TANK_01_LEVEL", "%", 0, 100),
    tag("LINE_PRESSURE_KPA", "kPa", 0, 1200),
    tag("PUMP_A_RPM", "rpm", 0, 3600),
    tag("LINE_PRESSURE_SP", "kPa", 300, 800, "sp"),
    tag("PUMP_A_RPM_CMD", "rpm", 0, 3600, "cmd"),
  ].map((item) => [item.name, item]),
);

export const PIC_201: Loop = {
  name: "PIC-201",
  description: "Line pressure",
  pv_tag: "LINE_PRESSURE_KPA",
  sp_tag: "LINE_PRESSURE_SP",
  op_tag: "PUMP_A_RPM_CMD",
  mode_tag: "PIC_201_MODE",
};

export function makeState(
  values: Record<string, number> = {},
  patch: Partial<StationState> = {},
): StationState {
  const all = {
    TANK_01_LEVEL: 55,
    LINE_PRESSURE_KPA: 620,
    PUMP_A_RPM: 2950,
    LINE_PRESSURE_SP: 620,
    PUMP_A_RPM_CMD: 2950,
    PIC_201_MODE: 1,
    ...values,
  };
  return {
    ...EMPTY_STATE,
    link: "live",
    ts: 1000,
    tags: Object.fromEntries(Object.entries(all).map(([name, v]) => [name, { v, q: "GOOD" }])),
    ...patch,
  };
}

export interface Call {
  method: string;
  path: string;
  body: unknown;
}

/** Replaces fetch, records the calls and answers all of them the same way. */
export function stubFetch(status = 200, payload: unknown = {}): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    calls.push({
      method: init.method ?? "GET",
      path,
      body: init.body ? JSON.parse(init.body as string) : undefined,
    });
    return new Response(JSON.stringify(payload), { status });
  });
  return calls;
}
