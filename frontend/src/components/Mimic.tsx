import { useRef, type ReactNode } from "react";
import { formatValue, needsAck, worstAlarm } from "../lib/format";
import { usePhase } from "../lib/hooks";
import type { StationState } from "../lib/stream";
import type { Alarm, TagInfo } from "../types";
import { PrioritySymbol } from "./PrioritySymbol";

interface Props {
  state: StationState;
  info: Record<string, TagInfo>;
  selectedLoop: string;
  onSelectLoop: (name: string) => void;
}

const TANK = { x: 440, y: 160, width: 130, height: 210 };

/** Y coordinate of a level inside the tank. */
export const levelY = (percent: number) =>
  TANK.y + TANK.height * (1 - Math.min(Math.max(percent, 0), 100) / 100);

function Pipe({ d, flow }: { d: string; flow: number }) {
  const ref = useRef<SVGPathElement>(null);
  // Zero flow stops the dashes; about 1200 L/min moves them at a calm walking pace.
  usePhase(flow / 30, (phase) => {
    ref.current?.setAttribute("stroke-dashoffset", String(-(phase % 18)));
  });
  return (
    <g className="pipe">
      <path d={d} />
      <path ref={ref} d={d} className={flow > 5 ? "flow" : "flow none"} />
    </g>
  );
}

function Impeller({ rpm, running, children }: { rpm: number; running: boolean; children: ReactNode }) {
  const ref = useRef<SVGGElement>(null);
  // A true 2950 rpm would alias on a 60 Hz screen, so it turns at 1/50 of real speed.
  usePhase((rpm / 60 / 50) * 360, (phase) => {
    ref.current?.setAttribute("transform", `rotate(${(phase % 360).toFixed(1)})`);
  });
  return (
    <g ref={ref} className="impeller" data-running={running}>
      {children}
    </g>
  );
}

function Valve({ x, y, open, label }: { x: number; y: number; open: number; label: string }) {
  return (
    <g transform={`translate(${x},${y})`} className="equipment" aria-label={label}>
      <path d="M0,0 V-16 M-9,-16 H9" className="stem" />
      <path d="M-18,-11 L18,11 V-11 L-18,11 Z" className={open > 2 ? "body on" : "body"} />
    </g>
  );
}

export function Mimic({ state, info, selectedLoop, onSelectLoop }: Props) {
  const { tags, alarms, esd, link } = state;
  const value = (tag: string) => tags[tag]?.v ?? 0;
  const rpm = value("PUMP_A_RPM");
  const compressor = value("COMP_K1_SPEED");
  const inflow = value("INLET_FLOW_LPM");
  const outflow = value("FLOW_RATE_LPM");
  const level = value("TANK_01_LEVEL");
  const limits = alarms.filter((alarm) => alarm.tag === "TANK_01_LEVEL");

  const readout = (tag: string, label: string, x: number, y: number) => (
    <Readout
      key={tag}
      x={x}
      y={y}
      label={label}
      text={formatValue(tags[tag], info[tag]?.decimals ?? 0)}
      unit={info[tag]?.unit ?? ""}
      uncertain={tags[tag]?.q === "UNCERTAIN"}
      alarm={worstAlarm(alarms, tag)}
    />
  );

  const bubble = (name: string, x: number, y: number) => {
    const [kind, number] = name.split("-");
    return (
      <g
        key={name}
        className={`bubble ${selectedLoop === name ? "selected" : ""}`}
        transform={`translate(${x},${y})`}
        role="button"
        tabIndex={0}
        aria-pressed={selectedLoop === name}
        aria-label={`Open controller ${name}`}
        onClick={() => onSelectLoop(name)}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            onSelectLoop(name);
          }
        }}
      >
        <circle r="21" />
        <path d="M-21,0 H21" />
        <text y="-5">{kind}</text>
        <text y="14">{number}</text>
      </g>
    );
  };

  return (
    <section className="panel mimic" aria-label="Process mimic" data-stale={link !== "live"}>
      <svg viewBox="0 25 1000 445" preserveAspectRatio="xMidYMid meet">
        {/* Pipes */}
        <Pipe d="M8,165 H110" flow={esd.tripped ? 0 : inflow} />
        <Pipe d="M240,130 V60 H429" flow={compressor * 24} />
        <Pipe d="M481,60 H992" flow={compressor * 24} />
        <Pipe d="M195,200 V260 H302" flow={inflow} />
        <Pipe d="M338,260 H385 V130 H505 V160" flow={inflow} />
        <Pipe d="M505,370 V405 H642" flow={outflow} />
        <Pipe d="M670,377 V300 H902" flow={outflow} />
        <Pipe d="M938,300 H992" flow={outflow} />
        <text x="8" y="150" className="stream">
          Feed
        </text>
        <text x="992" y="48" className="stream end">
          Gas export
        </text>
        <text x="992" y="326" className="stream end">
          Liquid export
        </text>

        {/* Signal lines */}
        <path className="signal" d="M440,190 H341 M320,211 V243" />
        <path className="signal" d="M340,60 V89 M361,110 H455 V87" />
        <path className="signal" d="M670,335 H631 M610,356 V388 H648" />

        {/* V-100 inlet separator */}
        <g className="equipment">
          <rect x="110" y="130" width="170" height="70" rx="34" className="body" />
          <text x="195" y="170" className="name">
            V-100
          </text>
        </g>

        {/* K-1 gas compressor */}
        <g className="equipment" transform="translate(455,60)">
          <circle r="26" className={compressor > 2 ? "body on" : "body"} />
          <Impeller rpm={compressor * 40} running={compressor > 2}>
            <path d="M0,-17 V17 M-17,0 H17" />
          </Impeller>
          <text x="38" y="-10" className="name start">
            K-1
          </text>
        </g>

        {/* FCV-101 inlet valve */}
        <Valve x={320} y={260} open={value("VALVE_INLET_POS")} label="Inlet valve FCV-101" />
        <text x="312" y="290" className="name end">
          FCV-101
        </text>

        {/* TANK-01 */}
        <g className="equipment">
          <rect {...TANK} rx="6" className="body" />
          <rect
            data-testid="tank-fill"
            x={TANK.x + 2}
            width={TANK.width - 4}
            y={levelY(level)}
            height={TANK.y + TANK.height - levelY(level)}
            className="fill"
          />
          {limits.map((alarm) => (
            <path
              key={alarm.id}
              d={`M${TANK.x + TANK.width},${levelY(alarm.setpoint)} h10`}
              className={`limit ${alarm.state !== "NORMAL" ? `limit-${alarm.priority}` : ""}`}
            />
          ))}
          <path
            d={`M${TANK.x + TANK.width + 2},${levelY(value("TANK_01_LEVEL_SP"))} l10,-6 v12 Z`}
            className="setpoint"
          />
          <text x="420" y="385" className="name end">
            TANK-01
          </text>
        </g>

        {/* P-A export pump */}
        <g className="equipment" transform="translate(670,405)">
          <path d="M-16,22 L-24,38 H24 L16,22" className="body" />
          <circle r="28" className={rpm > 20 ? "body on" : "body"} />
          <Impeller rpm={rpm} running={rpm > 20}>
            {[0, 72, 144, 216, 288].map((angle) => (
              <path key={angle} d="M0,-4 C8,-8 12,-14 8,-22" transform={`rotate(${angle})`} />
            ))}
          </Impeller>
          <text y="56" className="name">
            P-A
          </text>
        </g>

        {/* Export block valve, driven closed by the ESD */}
        <Valve x={920} y={300} open={esd.tripped ? 0 : 100} label="Export block valve" />

        {bubble("LIC-101", 320, 190)}
        {bubble("PIC-301", 340, 110)}
        {bubble("PIC-201", 610, 335)}

        {readout("SEP_PRESSURE_KPA", "Separator pressure", 98, 70)}
        {readout("COMP_K1_SPEED", "Compressor speed", 492, 72)}
        {readout("VALVE_INLET_POS", "Valve position", 255, 305)}
        {readout("INLET_FLOW_LPM", "Inlet flow", 255, 355)}
        {readout("TANK_01_LEVEL", "Level", 592, 180)}
        {readout("LINE_PRESSURE_KPA", "Line pressure", 706, 230)}
        {readout("FLOW_RATE_LPM", "Export flow", 846, 230)}
        {readout("PUMP_A_RPM", "Pump speed", 726, 340)}
        {readout("PUMP_A_CURRENT", "Motor current", 726, 392)}
        {readout("MOTOR_TEMP_C", "Motor temperature", 860, 392)}

        {esd.tripped && (
          <text x="884" y="326" className="esd-mark">
            ESD
          </text>
        )}
      </svg>
    </section>
  );
}

interface ReadoutProps {
  x: number;
  y: number;
  label: string;
  text: string;
  unit: string;
  uncertain: boolean;
  alarm: Alarm | undefined;
}

function Readout({ x, y, label, text, unit, uncertain, alarm }: ReadoutProps) {
  return (
    <g transform={`translate(${x},${y})`} className="readout">
      {alarm && (
        <>
          <rect x="-6" y="-2" width="130" height="46" rx="3" className={`mark mark-${alarm.priority}`} />
          <PrioritySymbol
            priority={alarm.priority}
            flashing={needsAck(alarm)}
            cleared={alarm.state === "UNACK_CLEARED"}
            x={100}
            y={18}
          />
        </>
      )}
      <text y="12" className="label">
        {label}
      </text>
      <text y="36" className="value">
        {text}
        <tspan dx="5" className="unit">
          {unit}
        </tspan>
        {uncertain && (
          <tspan dx="5" className="unit">
            (at range limit)
          </tspan>
        )}
      </text>
    </g>
  );
}
