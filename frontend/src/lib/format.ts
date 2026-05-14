import type { Alarm, AlarmKind, LiveValue, Priority } from "../types";

export const PRIORITIES: Priority[] = ["critical", "high", "medium", "low"];

export const KIND_LABEL: Record<AlarmKind, string> = {
  HIHI: "HI-HI",
  HI: "HI",
  LO: "LO",
  LOLO: "LO-LO",
  STATE: "TRIP",
};

/** A value with no usable reading is shown as dashes, never as a stale number. */
export function formatValue(value: LiveValue | undefined, decimals: number): string {
  if (!value || value.q === "BAD") return "----";
  return value.v.toFixed(decimals);
}

export function formatTime(ts: number | null): string {
  if (ts === null) return "";
  return new Date(ts * 1000).toLocaleTimeString([], { hour12: false });
}

export function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
  return `${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")} min`;
}

export const isAnnunciated = (alarm: Alarm) => alarm.state !== "NORMAL";
export const needsAck = (alarm: Alarm) =>
  alarm.state === "UNACK_ACTIVE" || alarm.state === "UNACK_CLEARED";

/** The alarm that should mark a tag on the mimic: unacknowledged first, then by priority. */
export function worstAlarm(alarms: Alarm[], tag: string): Alarm | undefined {
  const rank = (alarm: Alarm) =>
    PRIORITIES.indexOf(alarm.priority) + (alarm.state === "ACK_ACTIVE" ? 10 : 0);
  return alarms
    .filter((alarm) => alarm.tag === tag && isAnnunciated(alarm))
    .sort((a, b) => rank(a) - rank(b))[0];
}
