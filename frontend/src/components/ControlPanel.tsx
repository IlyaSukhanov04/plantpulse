import { useEffect, useState, type FormEvent } from "react";
import { api } from "../lib/api";
import { formatTime, formatValue } from "../lib/format";
import { useAction } from "../lib/hooks";
import type { StationState } from "../lib/stream";
import type { Alarm, Esd, Loop, TagInfo } from "../types";

interface Props {
  state: StationState;
  loops: Loop[];
  info: Record<string, TagInfo>;
  operator: string;
  selected: string;
  onSelect: (name: string) => void;
}

export function ControlPanel({ state, loops, info, operator, selected, onSelect }: Props) {
  return (
    <section className="panel controls" aria-label="Controllers">
      {loops.map((loop) => {
        const open = loop.name === selected;
        const auto = (state.tags[loop.mode_tag]?.v ?? 1) === 1;
        const pv = info[loop.pv_tag];
        return (
          <article key={loop.name} className={`loop ${open ? "open" : ""}`}>
            <h2>
              <button type="button" aria-expanded={open} onClick={() => onSelect(loop.name)}>
                <span>
                  {loop.name} <small>{loop.description}</small>
                </span>
                <span className="loop-summary">
                  {formatValue(state.tags[loop.pv_tag], pv?.decimals ?? 0)} {pv?.unit}
                  <b className={auto ? "" : "manual"}>{auto ? "AUTO" : "MANUAL"}</b>
                </span>
              </button>
            </h2>
            {open && <Faceplate loop={loop} auto={auto} state={state} info={info} operator={operator} />}
          </article>
        );
      })}
      <EsdControl esd={state.esd} operator={operator} />
    </section>
  );
}

interface FaceplateProps {
  loop: Loop;
  auto: boolean;
  state: StationState;
  info: Record<string, TagInfo>;
  operator: string;
}

function Faceplate({ loop, auto, state, info, operator }: FaceplateProps) {
  const { busy, error, run } = useAction();
  const pv = info[loop.pv_tag];
  const sp = info[loop.sp_tag];
  const op = info[loop.op_tag];
  if (!pv || !sp || !op) return null;
  const canWrite = !busy && operator.trim() !== "" && state.link === "live";
  const write = (tag: string, value: number) => run(() => api.writeTag(tag, value, operator));

  return (
    <div className="faceplate">
      <Bar
        label="PV"
        info={pv}
        value={state.tags[loop.pv_tag]?.v}
        marker={state.tags[loop.sp_tag]?.v}
        limits={state.alarms.filter((alarm) => alarm.tag === loop.pv_tag)}
      />
      <Bar label="OP" info={op} value={state.tags[loop.op_tag]?.v} />
      <div className="mode" role="group" aria-label={`${loop.name} mode`}>
        {(["AUTO", "MANUAL"] as const).map((mode) => {
          const active = auto === (mode === "AUTO");
          return (
            <button
              key={mode}
              type="button"
              aria-pressed={active}
              disabled={!canWrite}
              onClick={() => !active && write(loop.mode_tag, mode === "AUTO" ? 1 : 0)}
            >
              {mode === "AUTO" ? "Auto" : "Manual"}
            </button>
          );
        })}
      </div>
      <WriteField
        key={loop.sp_tag}
        label="Setpoint"
        info={sp}
        live={state.tags[loop.sp_tag]?.v}
        disabled={!canWrite}
        onWrite={(value) => write(loop.sp_tag, value)}
      />
      <WriteField
        key={loop.op_tag}
        label="Output"
        info={op}
        live={state.tags[loop.op_tag]?.v}
        disabled={!canWrite || auto || state.esd.tripped}
        hint={auto ? "Switch to manual to drive the output." : undefined}
        onWrite={(value) => write(loop.op_tag, value)}
      />
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

interface BarProps {
  label: string;
  info: TagInfo;
  value: number | undefined;
  marker?: number;
  limits?: Alarm[];
}

/** Moving analog indicator: position against range and limits reads faster than digits. */
function Bar({ label, info, value, marker, limits = [] }: BarProps) {
  const percent = (v: number) => ((v - info.lo) / (info.hi - info.lo)) * 100;
  return (
    <div className="bar">
      <span>{label}</span>
      <svg viewBox="0 0 100 16" preserveAspectRatio="none" aria-hidden="true">
        <rect width="100" height="16" className="bar-track" />
        {value !== undefined && <rect width={percent(value)} y="4" height="8" className="bar-value" />}
        {limits.map((alarm) => (
          <path
            key={alarm.id}
            d={`M${percent(alarm.setpoint)},0 V16`}
            className={`limit ${alarm.state !== "NORMAL" ? `limit-${alarm.priority}` : ""}`}
          />
        ))}
        {marker !== undefined && <path d={`M${percent(marker)},0 V16`} className="bar-setpoint" />}
      </svg>
      <span className="bar-number">
        {value === undefined ? "----" : value.toFixed(info.decimals)} {info.unit}
      </span>
    </div>
  );
}

interface WriteFieldProps {
  label: string;
  info: TagInfo;
  live: number | undefined;
  disabled: boolean;
  hint?: string;
  onWrite: (value: number) => Promise<boolean>;
}

function WriteField({ label, info, live, disabled, hint, onWrite }: WriteFieldProps) {
  // null means "not editing": the field follows the live value until someone types.
  const [draft, setDraft] = useState<string | null>(null);
  const shown = draft ?? (live === undefined ? "" : live.toFixed(info.decimals));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (draft === null || draft.trim() === "") return;
    if (await onWrite(Number(draft))) setDraft(null);
  };

  return (
    <form className="write" onSubmit={submit}>
      <label>
        {label}
        <input
          type="number"
          step="any"
          min={info.lo}
          max={info.hi}
          value={shown}
          disabled={disabled}
          title={hint ?? `${info.lo} to ${info.hi} ${info.unit}`}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => event.key === "Escape" && setDraft(null)}
        />
        <span className="unit">{info.unit}</span>
      </label>
      <button type="submit" disabled={disabled || draft === null}>
        Write
      </button>
    </form>
  );
}

const ARM_MS = 5000;

function EsdControl({ esd, operator }: { esd: Esd; operator: string }) {
  const { busy, error, run, clearError } = useAction();
  const [armed, setArmed] = useState(false);
  const canAct = !busy && operator.trim() !== "";

  useEffect(() => {
    if (!armed) return;
    const timer = setTimeout(() => setArmed(false), ARM_MS);
    return () => clearTimeout(timer);
  }, [armed]);

  // An error from before the state changed no longer applies.
  useEffect(clearError, [clearError, esd.tripped]);

  return (
    <article className={`esd ${esd.tripped ? "tripped" : ""}`}>
      <h2>
        Emergency shutdown <span>{esd.tripped ? "TRIPPED" : "Healthy"}</span>
      </h2>
      {esd.tripped ? (
        <>
          <p>
            Cause: {esd.cause}, at {formatTime(esd.since)}
          </p>
          {esd.reset_blockers.length > 0 && (
            <p>Reset is blocked: {esd.reset_blockers.join("; ")}.</p>
          )}
          <button
            type="button"
            disabled={!canAct || esd.reset_blockers.length > 0}
            onClick={() => run(() => api.resetEsd(operator))}
          >
            Reset ESD
          </button>
        </>
      ) : (
        <button
          type="button"
          className={armed ? "danger" : ""}
          disabled={!canAct}
          onClick={() => {
            if (armed) void run(() => api.tripEsd(operator));
            setArmed(!armed);
          }}
        >
          {armed ? "Press again to trip" : "Trip station"}
        </button>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </article>
  );
}
