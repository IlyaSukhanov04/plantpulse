export type Quality = "GOOD" | "UNCERTAIN" | "BAD";

export interface TagInfo {
  name: string;
  description: string;
  unit: string;
  lo: number;
  hi: number;
  decimals: number;
  kind: "pv" | "sp" | "cmd" | "mode" | "status";
  writable: boolean;
}

export interface LiveValue {
  v: number;
  q: Quality;
}

export type Priority = "critical" | "high" | "medium" | "low";
export type AlarmState = "NORMAL" | "UNACK_ACTIVE" | "ACK_ACTIVE" | "UNACK_CLEARED";
export type AlarmKind = "HIHI" | "HI" | "LO" | "LOLO" | "STATE";

export interface Alarm {
  id: string;
  tag: string;
  kind: AlarmKind;
  priority: Priority;
  message: string;
  response: string;
  setpoint: number;
  deadband: number;
  on_delay: number;
  enabled: boolean;
  unit: string;
  state: AlarmState;
  value: number;
  suppressed: boolean;
  active_since: number | null;
  cleared_at: number | null;
  acked_at: number | null;
  acked_by: string | null;
  ack_note: string | null;
  shelved_until: number | null;
  shelved_by: string | null;
  shelve_reason: string | null;
}

export interface Esd {
  tripped: boolean;
  cause: string | null;
  since: number | null;
  reset_blockers: string[];
}

export interface Fault {
  type: string;
  label: string;
  description: string;
  active: boolean;
  severity: number | null;
  target: string | null;
  injected_at: number | null;
  expires_at: number | null;
  intensity: number;
}

export interface Loop {
  name: string;
  description: string;
  pv_tag: string;
  sp_tag: string;
  op_tag: string;
  mode_tag: string;
}

export interface StreamMessage {
  ts: number;
  tags: Record<string, LiveValue>;
  esd: Esd;
  faults: Fault[];
  alarms?: Alarm[];
}

export interface TrendPoint {
  ts: number;
  avg: number;
  min: number;
  max: number;
  last: number;
}

export interface Trend {
  start: number;
  end: number;
  resolution: string;
  bucket_s: number;
  series: Record<string, TrendPoint[]>;
}

export interface AlarmEvent {
  id: number;
  ts: number;
  alarm_id: string;
  event: string;
  state: AlarmState;
  priority: Priority;
  value: number;
  operator: string | null;
  note: string | null;
}

export interface AuditEntry {
  id: number;
  ts: number;
  operator: string;
  source: string;
  action: string;
  target: string;
  old_value: string | null;
  new_value: string | null;
  note: string | null;
}
