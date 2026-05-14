import { describe, expect, it, vi } from "vitest";
import { makeAlarm, stubFetch } from "../test/fixtures";
import { api, ApiError } from "./api";
import { formatDuration, formatValue, worstAlarm } from "./format";

describe("formatValue", () => {
  it("rounds to the tag's precision", () => {
    expect(formatValue({ v: 55.06, q: "GOOD" }, 1)).toBe("55.1");
  });
  it("shows dashes instead of a value that cannot be trusted", () => {
    expect(formatValue({ v: 55, q: "BAD" }, 1)).toBe("----");
    expect(formatValue(undefined, 1)).toBe("----");
  });
});

it("formats durations", () => {
  expect([59, 61, 3660].map(formatDuration)).toEqual(["59 s", "1 min 01 s", "1 h 01 min"]);
});

describe("worstAlarm", () => {
  const hi = makeAlarm({ kind: "HI", priority: "high", state: "UNACK_ACTIVE" });
  const hihi = makeAlarm({ kind: "HIHI", priority: "critical", state: "UNACK_ACTIVE" });
  const tag = hi.tag;

  it("prefers higher priority", () => {
    expect(worstAlarm([hi, hihi], tag)).toBe(hihi);
  });
  it("prefers an unacknowledged alarm over an acknowledged one", () => {
    expect(worstAlarm([hi, { ...hihi, state: "ACK_ACTIVE" }], tag)).toBe(hi);
  });
  it("ignores normal alarms and other tags", () => {
    expect(worstAlarm([{ ...hihi, state: "NORMAL" }], tag)).toBeUndefined();
    expect(worstAlarm([hihi], "TANK_01_LEVEL")).toBeUndefined();
  });
});

describe("api errors", () => {
  it("passes the backend's reason on", async () => {
    stubFetch(409, { detail: "PIC-201 is in AUTO" });
    await expect(api.writeTag("PUMP_A_RPM_CMD", 1, "OP")).rejects.toThrow("PIC-201 is in AUTO");
  });
  it("flattens validation errors", async () => {
    stubFetch(422, { detail: [{ loc: ["body", "value"], msg: "Input should be a number" }] });
    await expect(api.writeTag("X", 1, "OP")).rejects.toThrow("value: Input should be a number");
  });
  it("explains an unreachable backend", async () => {
    vi.stubGlobal("fetch", () => Promise.reject(new TypeError("Failed to fetch")));
    await expect(api.tags()).rejects.toThrow(ApiError);
    await expect(api.tags()).rejects.toThrow("did not answer");
  });
});
