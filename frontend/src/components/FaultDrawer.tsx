import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useAction } from "../lib/hooks";
import type { Fault, TagInfo } from "../types";

const DRIFT_TARGETS = ["TANK_01_LEVEL", "LINE_PRESSURE_KPA", "MOTOR_TEMP_C", "FLOW_RATE_LPM"];

interface Props {
  faults: Fault[];
  info: Record<string, TagInfo>;
  operator: string;
  onClose: () => void;
}

/**
 * Slides over the controllers only. The mimic, the alarm banner and the alarm
 * list stay in view, because watching them react is the point.
 */
export function FaultDrawer({ faults, info, operator, onClose }: Props) {
  useEffect(() => {
    const close = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [onClose]);

  return (
    <aside className="panel drawer" aria-label="Fault injection">
      <div className="panel-head">
        <h2>Fault injection</h2>
        <span className="spacer" />
        <button type="button" onClick={onClose}>
          Close
        </button>
      </div>
      {faults.map((fault) => (
        <FaultCard key={fault.type} fault={fault} info={info} operator={operator} />
      ))}
    </aside>
  );
}

function FaultCard({ fault, info, operator }: { fault: Fault; info: Props["info"]; operator: string }) {
  const { busy, error, run } = useAction();
  const [severity, setSeverity] = useState(Math.round((fault.severity ?? 0.85) * 100));
  const [target, setTarget] = useState(fault.target ?? DRIFT_TARGETS[0]);
  const drifts = fault.type === "sensor_drift";
  const canAct = !busy && operator.trim() !== "";
  const inject = () =>
    run(() => api.injectFault(fault.type, operator, severity / 100, drifts ? target : undefined));

  return (
    <article className={`fault ${fault.active ? "active" : ""}`}>
      <h3>{fault.label}</h3>
      <p>{fault.description}</p>
      {drifts && (
        <label>
          Transmitter
          <select value={target} onChange={(event) => setTarget(event.target.value)}>
            {DRIFT_TARGETS.map((tag) => (
              <option key={tag} value={tag}>
                {info[tag]?.description ?? tag}
              </option>
            ))}
          </select>
        </label>
      )}
      <label>
        Severity
        <input
          type="range"
          min="5"
          max="100"
          step="5"
          value={severity}
          onChange={(event) => setSeverity(Number(event.target.value))}
        />
        <output>{severity} %</output>
      </label>
      {/* Shows the ramp, which is still running down for a moment after a clear. */}
      <progress max="1" value={fault.intensity} aria-label={`${fault.label} intensity`} />
      <div className="fault-actions">
        <button type="button" disabled={!canAct} onClick={inject}>
          {fault.active ? "Update" : "Inject"}
        </button>
        <button
          type="button"
          disabled={!canAct || !fault.active}
          onClick={() => run(() => api.clearFault(fault.type, operator))}
        >
          Clear
        </button>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </article>
  );
}
