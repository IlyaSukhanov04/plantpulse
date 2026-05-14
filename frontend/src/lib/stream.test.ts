import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeAlarm } from "../test/fixtures";
import { STALE_AFTER_MS, StationStream } from "./stream";

class FakeSocket {
  static all: FakeSocket[] = [];
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  closed = false;
  constructor(readonly url: string) {
    FakeSocket.all.push(this);
  }
  close() {
    this.closed = true;
  }
  receive(message: object) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
}

const message = (level: number, extra = {}) => ({
  ts: 1,
  tags: { TANK_01_LEVEL: { v: level, q: "GOOD" } },
  esd: { tripped: false, cause: null, since: null, reset_blockers: [] },
  faults: [],
  ...extra,
});

describe("StationStream", () => {
  let stream: StationStream;
  const socket = () => FakeSocket.all.at(-1)!;

  beforeEach(() => {
    vi.useFakeTimers();
    FakeSocket.all = [];
    vi.stubGlobal("WebSocket", FakeSocket);
    stream = new StationStream("ws://test/ws/tags");
    stream.start();
  });

  it("keeps the last alarm list but refreshes its values", () => {
    const alarm = makeAlarm({ tag: "TANK_01_LEVEL", kind: "HI", value: 81 });
    socket().receive(message(81, { alarms: [alarm] }));
    socket().receive(message(84));
    expect(stream.getState().link).toBe("live");
    expect(stream.getState().alarms).toEqual([{ ...alarm, value: 84 }]);
  });

  it("reports silence as a lost link and reconnects", () => {
    socket().receive(message(50));
    const first = socket();
    vi.advanceTimersByTime(STALE_AFTER_MS);
    expect(stream.getState().link).toBe("lost");
    expect(first.closed).toBe(true);
    vi.advanceTimersByTime(500);
    expect(FakeSocket.all).toHaveLength(2);
    socket().receive(message(51));
    expect(stream.getState().link).toBe("live");
  });

  it("backs off while the server stays away", () => {
    for (const delay of [500, 1000, 2000, 4000, 5000, 5000]) {
      const count = FakeSocket.all.length;
      socket().onclose?.();
      vi.advanceTimersByTime(delay - 1);
      expect(FakeSocket.all).toHaveLength(count);
      vi.advanceTimersByTime(1);
      expect(FakeSocket.all).toHaveLength(count + 1);
    }
  });

  it("does not reconnect after stop", () => {
    stream.stop();
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.all).toHaveLength(1);
    expect(socket().closed).toBe(true);
  });
});
