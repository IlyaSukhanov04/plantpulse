import { Fragment, useCallback, useState, type FormEvent } from "react";
import { api } from "../lib/api";
import { formatDuration, formatTime, isAnnunciated, KIND_LABEL, needsAck } from "../lib/format";
import { useAction, usePolling } from "../lib/hooks";
import type { Alarm } from "../types";
import { PrioritySymbol } from "./PrioritySymbol";

const TABS = ["Active", "Shelved", "Settings", "Events", "Audit"] as const;
type Tab = (typeof TABS)[number];

interface Props {
  alarms: Alarm[];
  operator: string;
  now: number;
}

export function AlarmPanel({ alarms, operator, now }: Props) {
  const [tab, setTab] = useState<Tab>("Active");
  const active = alarms.filter(isAnnunciated);
  const shelved = alarms.filter((alarm) => alarm.shelved_until !== null);
  const counts: Partial<Record<Tab, number>> = { Active: active.length, Shelved: shelved.length };

  return (
    <section className="panel alarms" aria-label="Alarms and logs">
      <div className="panel-head" role="tablist">
        {TABS.map((name) => (
          <button key={name} type="button" role="tab" aria-selected={tab === name} onClick={() => setTab(name)}>
            {name}
            {counts[name] ? ` (${counts[name]})` : ""}
          </button>
        ))}
      </div>
      <div className="table-scroll" role="tabpanel" aria-label={tab}>
        {tab === "Active" && <ActiveTable alarms={active} operator={operator} />}
        {tab === "Shelved" && <ShelvedTable alarms={shelved} operator={operator} now={now} />}
        {tab === "Settings" && <SettingsTable alarms={alarms} operator={operator} />}
        {tab === "Events" && <EventTable />}
        {tab === "Audit" && <AuditTable />}
      </div>
    </section>
  );
}

const STATE_TEXT: Record<Alarm["state"], string> = {
  NORMAL: "Normal",
  UNACK_ACTIVE: "Active, unacknowledged",
  ACK_ACTIVE: "Active, acknowledged",
  UNACK_CLEARED: "Cleared, unacknowledged",
};

type Open = { id: string; action: "ack" | "shelve" } | null;

function ActiveTable({ alarms, operator }: { alarms: Alarm[]; operator: string }) {
  const [open, setOpen] = useState<Open>(null);
  if (alarms.length === 0) return <p className="empty">No active alarms.</p>;
  return (
    <table>
      <thead>
        <tr>
          <th>Pri</th>
          <th>Time</th>
          <th>Alarm</th>
          <th>Limit</th>
          <th className="number">Value</th>
          <th>State</th>
          <th>
            <span className="visually-hidden">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {alarms.map((alarm) => (
          <Fragment key={alarm.id}>
            <tr className={needsAck(alarm) ? "unack" : ""}>
              <td>
                <PrioritySymbol
                  priority={alarm.priority}
                  flashing={needsAck(alarm)}
                  cleared={alarm.state === "UNACK_CLEARED"}
                />
              </td>
              <td>{formatTime(alarm.active_since)}</td>
              <td>
                {alarm.message}
                <small>{alarm.tag}</small>
              </td>
              <td>
                {KIND_LABEL[alarm.kind]} {alarm.kind !== "STATE" && alarm.setpoint}
              </td>
              <td className="number">
                {alarm.kind === "STATE" ? "" : `${alarm.value.toFixed(1)} ${alarm.unit}`}
              </td>
              <td>
                {STATE_TEXT[alarm.state]}
                {alarm.state === "ACK_ACTIVE" && (
                  <small>
                    {alarm.acked_by}
                    {alarm.ack_note && `: ${alarm.ack_note}`}
                  </small>
                )}
              </td>
              <td className="actions">
                {needsAck(alarm) && (
                  <button type="button" onClick={() => setOpen({ id: alarm.id, action: "ack" })}>
                    Acknowledge
                  </button>
                )}
                <button type="button" onClick={() => setOpen({ id: alarm.id, action: "shelve" })}>
                  Shelve
                </button>
              </td>
            </tr>
            {open?.id === alarm.id && (
              <tr className="form-row">
                <td colSpan={7}>
                  <ActionForm
                    key={open.action}
                    alarm={alarm}
                    action={open.action}
                    operator={operator}
                    onDone={() => setOpen(null)}
                  />
                </td>
              </tr>
            )}
          </Fragment>
        ))}
      </tbody>
    </table>
  );
}

const SHELVE_CHOICES = [
  [600, "10 min"],
  [1800, "30 min"],
  [3600, "1 h"],
  [28800, "8 h"],
] as const;

interface ActionFormProps {
  alarm: Alarm;
  action: "ack" | "shelve";
  operator: string;
  onDone: () => void;
}

function ActionForm({ alarm, action, operator, onDone }: ActionFormProps) {
  const { busy, error, run } = useAction();
  const [note, setNote] = useState("");
  const [duration, setDuration] = useState<number>(SHELVE_CHOICES[0][0]);
  const shelving = action === "shelve";

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const done = await run(() =>
      shelving
        ? api.shelve(alarm.id, operator, duration, note)
        : api.acknowledge(alarm.id, operator, note),
    );
    if (done) onDone();
  };

  return (
    <form className="action-form" onSubmit={submit} onKeyDown={(e) => e.key === "Escape" && onDone()}>
      {alarm.response && <p>{alarm.response}</p>}
      <label>
        {shelving ? "Reason" : "Note (optional)"}
        <input autoFocus value={note} maxLength={500} required={shelving} onChange={(e) => setNote(e.target.value)} />
      </label>
      {shelving && (
        <label>
          For
          <select value={duration} onChange={(e) => setDuration(Number(e.target.value))}>
            {SHELVE_CHOICES.map(([seconds, label]) => (
              <option key={seconds} value={seconds}>
                {label}
              </option>
            ))}
          </select>
        </label>
      )}
      <button type="submit" className="primary" disabled={busy || !operator.trim()}>
        {shelving ? "Shelve" : "Acknowledge"} as {operator.trim() || "(no operator)"}
      </button>
      <button type="button" onClick={onDone}>
        Cancel
      </button>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

function ShelvedTable({ alarms, operator, now }: Props) {
  const { busy, error, run } = useAction();
  if (alarms.length === 0) return <p className="empty">Nothing is shelved.</p>;
  return (
    <>
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr>
            <th>Pri</th>
            <th>Alarm</th>
            <th>Reason</th>
            <th>By</th>
            <th>Returns in</th>
            <th>
              <span className="visually-hidden">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {alarms.map((alarm) => (
            <tr key={alarm.id}>
              <td>
                <PrioritySymbol priority={alarm.priority} cleared />
              </td>
              <td>
                {alarm.message}
                <small>{alarm.tag}</small>
              </td>
              <td>{alarm.shelve_reason}</td>
              <td>{alarm.shelved_by}</td>
              <td>{formatDuration((alarm.shelved_until ?? now) - now)}</td>
              <td className="actions">
                <button
                  type="button"
                  disabled={busy || !operator.trim()}
                  onClick={() => run(() => api.unshelve(alarm.id, operator))}
                >
                  Unshelve
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

function SettingsTable({ alarms, operator }: { alarms: Alarm[]; operator: string }) {
  // Keep a fixed order here; the live list reorders itself as alarms come and go.
  const rows = alarms
    .filter((alarm) => alarm.kind !== "STATE")
    .sort((a, b) => a.tag.localeCompare(b.tag) || b.setpoint - a.setpoint);
  return (
    <table>
      <thead>
        <tr>
          <th>Pri</th>
          <th>Alarm</th>
          <th>Limit</th>
          <th>Deadband</th>
          <th>On-delay (s)</th>
          <th>
            <span className="visually-hidden">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map((alarm) => (
          <SettingsRow key={alarm.id} alarm={alarm} operator={operator} />
        ))}
      </tbody>
    </table>
  );
}

type Setting = "setpoint" | "deadband" | "on_delay";
const SETTINGS: [Setting, string][] = [
  ["setpoint", "limit"],
  ["deadband", "deadband"],
  ["on_delay", "on-delay"],
];

function SettingsRow({ alarm, operator }: { alarm: Alarm; operator: string }) {
  const { busy, error, run } = useAction();
  const [draft, setDraft] = useState<Partial<Record<Setting, string>>>({});

  const save = async () => {
    const changes = Object.fromEntries(
      Object.entries(draft)
        .filter(([, text]) => text.trim() !== "")
        .map(([field, text]) => [field, Number(text)]),
    );
    if (await run(() => api.configureAlarm(alarm.id, operator, changes))) setDraft({});
  };

  return (
    <tr>
      <td>
        <PrioritySymbol priority={alarm.priority} />
      </td>
      <td>
        {alarm.message}
        <small>{error ? <span className="error">{error}</span> : `${alarm.tag}, ${alarm.unit}`}</small>
      </td>
      {SETTINGS.map(([field, label]) => (
        <td key={field}>
          <input
            type="number"
            step="any"
            aria-label={`${alarm.message} ${label}`}
            value={draft[field] ?? alarm[field]}
            onChange={(event) => setDraft({ ...draft, [field]: event.target.value })}
          />
        </td>
      ))}
      <td className="actions">
        <button
          type="button"
          disabled={busy || Object.keys(draft).length === 0 || !operator.trim()}
          onClick={save}
        >
          Save
        </button>
      </td>
    </tr>
  );
}

function EventTable() {
  const events = usePolling(useCallback(() => api.alarmEvents(), []), 2000);
  if (!events) return <p className="empty">Loading events.</p>;
  if (events.length === 0) return <p className="empty">No alarm events recorded yet.</p>;
  return (
    <table>
      <thead>
        <tr>
          <th>Pri</th>
          <th>Time</th>
          <th>Alarm</th>
          <th>Event</th>
          <th className="number">Value</th>
          <th>Operator</th>
          <th>Note</th>
        </tr>
      </thead>
      <tbody>
        {events.map((event) => (
          <tr key={event.id}>
            <td>
              <PrioritySymbol priority={event.priority} cleared={event.event !== "ACTIVE"} />
            </td>
            <td>{formatTime(event.ts)}</td>
            <td className="tag">{event.alarm_id}</td>
            <td>{event.event}</td>
            <td className="number">{event.value.toFixed(1)}</td>
            <td>{event.operator}</td>
            <td>{event.note}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function AuditTable() {
  const rows = usePolling(useCallback(() => api.audit(), []), 2000);
  if (!rows) return <p className="empty">Loading the audit log.</p>;
  if (rows.length === 0) return <p className="empty">No operator actions recorded yet.</p>;
  return (
    <table>
      <thead>
        <tr>
          <th>Time</th>
          <th>Operator</th>
          <th>Via</th>
          <th>Action</th>
          <th>Target</th>
          <th>Change</th>
          <th>Note</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.id}>
            <td>{formatTime(row.ts)}</td>
            <td>{row.operator}</td>
            <td>{row.source}</td>
            <td>{row.action.replaceAll("_", " ")}</td>
            <td className="tag">{row.target}</td>
            <td>{[row.old_value, row.new_value].filter((v) => v !== null).join(" → ")}</td>
            <td>{row.note}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
