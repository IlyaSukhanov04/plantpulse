import { describe, expect, it } from "vitest";
import type { TrendPoint } from "../types";
import { bandPath, fitScale, linePath, nearest, segments, timeTicks } from "./chart";

const point = (ts: number, avg: number, spread = 0): TrendPoint => ({
  ts,
  avg,
  min: avg - spread,
  max: avg + spread,
  last: avg,
});

describe("fitScale", () => {
  it("covers the bucket extremes and any extra values", () => {
    const scale = fitScale([point(0, 50, 10)], 100, [80]);
    expect(scale.lo).toBeLessThan(40);
    expect(scale.hi).toBeGreaterThan(80);
  });

  it("does not blow sensor noise up to full height", () => {
    const { lo, hi } = fitScale([point(0, 620), point(1, 620.5)], 1200);
    expect(hi - lo).toBeGreaterThan(48);
  });

  it("falls back to the span without data", () => {
    expect(fitScale([], 100)).toEqual({ lo: 0, hi: 100 });
  });
});

it("splits a series at recording gaps", () => {
  const parts = segments([point(0, 1), point(5, 1), point(30, 1), point(35, 1)], 5);
  expect(parts.map((part) => part.map((p) => p.ts))).toEqual([
    [0, 5],
    [30, 35],
  ]);
});

it("draws the average line and the min/max band", () => {
  const same = (v: number) => v;
  const points = [point(0, 10, 1), point(5, 20, 2)];
  expect(linePath(points, same, same)).toBe("M0.0,10.0L5.0,20.0");
  expect(bandPath(points, same, same)).toBe("M0.0,11.0L5.0,22.0L5.0,18.0L0.0,9.0Z");
});

it("puts ticks on round times", () => {
  expect(timeTicks(1003, 1303, 5)).toEqual([1020, 1080, 1140, 1200, 1260]);
});

it("finds the point nearest to the cursor", () => {
  expect(nearest([point(0, 1), point(10, 2)], 6)?.ts).toBe(10);
  expect(nearest([], 6)).toBeUndefined();
});
