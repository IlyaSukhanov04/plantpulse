import type { TrendPoint } from "../types";

export interface Scale {
  lo: number;
  hi: number;
}

/** Y range that fits the data with some air, never narrower than 4 % of the instrument span. */
export function fitScale(points: TrendPoint[], span: number, include: number[] = []): Scale {
  const values = [...points.flatMap((p) => [p.min, p.max]), ...include];
  if (values.length === 0) return { lo: 0, hi: span };
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  const missing = span * 0.04 - (hi - lo);
  if (missing > 0) {
    lo -= missing / 2;
    hi += missing / 2;
  }
  const pad = (hi - lo) * 0.12;
  return { lo: lo - pad, hi: hi + pad };
}

/** Splits a series wherever a bucket is missing, so recording gaps stay visible. */
export function segments(points: TrendPoint[], bucket: number): TrendPoint[][] {
  const result: TrendPoint[][] = [];
  for (const point of points) {
    const current = result.at(-1);
    const previous = current?.at(-1);
    if (current && previous && point.ts - previous.ts <= bucket * 1.5) current.push(point);
    else result.push([point]);
  }
  return result;
}

type Project = (value: number) => number;

const xy = (x: number, y: number) => `${x.toFixed(1)},${y.toFixed(1)}`;

export function linePath(points: TrendPoint[], x: Project, y: Project): string {
  return points.map((p, i) => `${i ? "L" : "M"}${xy(x(p.ts), y(p.avg))}`).join("");
}

/** Closed outline from the bucket maxima and back along the minima. */
export function bandPath(points: TrendPoint[], x: Project, y: Project): string {
  const top = points.map((p) => xy(x(p.ts), y(p.max)));
  const bottom = points.map((p) => xy(x(p.ts), y(p.min))).reverse();
  return `M${[...top, ...bottom].join("L")}Z`;
}

/** Round tick times that fit ``count`` or fewer labels between start and end. */
export function timeTicks(start: number, end: number, count: number): number[] {
  const steps = [10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 21600];
  const step = steps.find((s) => (end - start) / s <= count) ?? 43200;
  const ticks = [];
  for (let t = Math.ceil(start / step) * step; t <= end; t += step) ticks.push(t);
  return ticks;
}

export function nearest(points: TrendPoint[], ts: number): TrendPoint | undefined {
  let best: TrendPoint | undefined;
  for (const point of points) {
    if (!best || Math.abs(point.ts - ts) < Math.abs(best.ts - ts)) best = point;
  }
  return best;
}
