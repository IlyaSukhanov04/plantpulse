import { useCallback, useRef, useState, type PointerEvent } from "react";
import { api, trendQuery } from "../lib/api";
import { bandPath, fitScale, linePath, nearest, segments, timeTicks } from "../lib/chart";
import { formatTime } from "../lib/format";
import { usePolling, useWidth } from "../lib/hooks";
import type { Alarm, TagInfo, Trend } from "../types";

const WINDOWS = ["1m", "5m", "15m", "1h"] as const;
const LANE_HEIGHT = 60;
const AXIS_WIDTH = 44;
const REFRESH_MS: Record<string, number> = { "1m": 1000, "5m": 1000, "15m": 3000, "1h": 10000 };

interface Props {
  info: Record<string, TagInfo>;
  alarms: Alarm[];
}

/**
 * Stacked strip charts on one time axis. Each tag keeps its own engineering
 * scale, so there is no second axis to misread and no need for coloured pens.
 */
export function TrendPanel({ info, alarms }: Props) {
  const [window, setWindow] = useState<string>("5m");
  const [tags, setTags] = useState(["LINE_PRESSURE_KPA", "TANK_01_LEVEL", "MOTOR_TEMP_C"]);
  const [cursor, setCursor] = useState<number | null>(null);
  const load = useCallback(() => api.trend(tags, window), [tags, window]);
  const trend = usePolling(load, REFRESH_MS[window] ?? 5000);
  const plot = useRef<HTMLDivElement>(null);
  const width = useWidth(plot, 600);

  const choices = Object.values(info).filter((tag) => tag.kind === "pv");
  const plotWidth = Math.max(width - AXIS_WIDTH, 50);
  const toX = (ts: number) =>
    trend ? AXIS_WIDTH + ((ts - trend.start) / (trend.end - trend.start)) * plotWidth : 0;

  // Leave out labels that would be cut off at either end of the axis.
  const ticks = trend
    ? timeTicks(trend.start, trend.end, Math.max(Math.floor(plotWidth / 90), 2)).filter(
        (ts) => toX(ts) > AXIS_WIDTH + 10 && toX(ts) < width - 26,
      )
    : [];

  const track = (event: PointerEvent<HTMLDivElement>) => {
    if (!trend) return;
    const x = event.clientX - event.currentTarget.getBoundingClientRect().left - AXIS_WIDTH;
    setCursor(x < 0 ? null : trend.start + (x / plotWidth) * (trend.end - trend.start));
  };

  return (
    <section className="panel trend" aria-label="Trends">
      <div className="panel-head">
        <h2>Trend</h2>
        <div className="segmented" role="group" aria-label="Trend window">
          {WINDOWS.map((name) => (
            <button key={name} type="button" aria-pressed={name === window} onClick={() => setWindow(name)}>
              {name}
            </button>
          ))}
        </div>
        <span className="spacer" />
        {(["csv", "json"] as const).map((format) => (
          <a key={format} href={`/api/historian/export?${trendQuery(tags, window)}&format=${format}`} download>
            Export {format.toUpperCase()}
          </a>
        ))}
      </div>
      <div ref={plot} className="lanes" onPointerMove={track} onPointerLeave={() => setCursor(null)}>
        {tags.map((tag, index) => (
          <div key={index} className="lane">
            <div className="lane-head">
              <select
                aria-label={`Trend ${index + 1} tag`}
                value={tag}
                onChange={(event) => setTags(tags.map((old, i) => (i === index ? event.target.value : old)))}
              >
                {choices.length === 0 && <option>{tag}</option>}
                {choices.map((choice) => (
                  <option key={choice.name} value={choice.name}>
                    {choice.description}
                  </option>
                ))}
              </select>
              <LaneValue trend={trend} info={info[tag]} tag={tag} cursor={cursor} />
            </div>
            {trend && info[tag] && (
              <Lane
                trend={trend}
                info={info[tag]}
                limits={alarms.filter((alarm) => alarm.tag === tag)}
                width={width}
                toX={toX}
                cursor={cursor}
              />
            )}
          </div>
        ))}
        {trend && (
          <svg width={width} height="16" className="time-axis" aria-hidden="true">
            {ticks.map((ts) => (
              <text key={ts} x={toX(ts)} y="12">
                {formatTime(ts)}
              </text>
            ))}
          </svg>
        )}
      </div>
    </section>
  );
}

interface LaneValueProps {
  trend: Trend | null;
  info: TagInfo | undefined;
  tag: string;
  cursor: number | null;
}

function LaneValue({ trend, info, tag, cursor }: LaneValueProps) {
  const points = trend?.series[tag] ?? [];
  const point = cursor === null ? points.at(-1) : nearest(points, cursor);
  if (!point || !info) return <span className="lane-value">No data</span>;
  return (
    <span className="lane-value">
      <b>{(cursor === null ? point.last : point.avg).toFixed(info.decimals)}</b> {info.unit}
      {cursor !== null && <time> at {formatTime(point.ts)}</time>}
    </span>
  );
}

interface LaneProps {
  trend: Trend;
  info: TagInfo;
  limits: Alarm[];
  width: number;
  toX: (ts: number) => number;
  cursor: number | null;
}

function Lane({ trend, info, limits, width, toX, cursor }: LaneProps) {
  const points = trend.series[info.name] ?? [];
  const standing = limits.filter((alarm) => alarm.state !== "NORMAL").map((alarm) => alarm.setpoint);
  const scale = fitScale(points, info.hi - info.lo, standing);
  const toY = (v: number) => LANE_HEIGHT * (1 - (v - scale.lo) / (scale.hi - scale.lo));
  const labels = [scale.lo + (scale.hi - scale.lo) * 0.85, scale.lo + (scale.hi - scale.lo) * 0.15];

  return (
    <svg width={width} height={LANE_HEIGHT} role="img" aria-label={`${info.description} trend`}>
      <rect x={AXIS_WIDTH} width={Math.max(width - AXIS_WIDTH, 0)} height={LANE_HEIGHT} className="plot" />
      {labels.map((v) => (
        <text key={v} x={AXIS_WIDTH - 6} y={toY(v) + 4} className="axis">
          {v.toFixed(info.hi - info.lo > 300 ? 0 : 1)}
        </text>
      ))}
      {limits
        .filter((alarm) => alarm.setpoint > scale.lo && alarm.setpoint < scale.hi)
        .map((alarm) => (
          <path
            key={alarm.id}
            d={`M${AXIS_WIDTH},${toY(alarm.setpoint)} H${width}`}
            className={`limit ${alarm.state !== "NORMAL" ? `limit-${alarm.priority}` : ""}`}
          />
        ))}
      {segments(points, trend.bucket_s).map((segment) => (
        <g key={segment[0]?.ts}>
          <path d={bandPath(segment, toX, toY)} className="band" />
          <path d={linePath(segment, toX, toY)} className="line" />
        </g>
      ))}
      {cursor !== null && <path d={`M${toX(cursor)},0 V${LANE_HEIGHT}`} className="cursor" />}
    </svg>
  );
}
