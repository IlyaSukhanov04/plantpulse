import { useEffect, useState, useSyncExternalStore } from "react";
import type { Alarm, Esd, Fault, LiveValue, StreamMessage } from "../types";

/** With no message for this long, the values on screen can no longer be trusted. */
export const STALE_AFTER_MS = 3000;
const RETRY_MIN_MS = 500;
const RETRY_MAX_MS = 5000;

export interface StationState {
  link: "connecting" | "live" | "lost";
  ts: number;
  tags: Record<string, LiveValue>;
  alarms: Alarm[];
  esd: Esd;
  faults: Fault[];
}

export const EMPTY_STATE: StationState = {
  link: "connecting",
  ts: 0,
  tags: {},
  alarms: [],
  esd: { tripped: false, cause: null, since: null, reset_blockers: [] },
  faults: [],
};

/** WebSocket client that reconnects by itself and notices a silent connection. */
export class StationStream {
  private state = EMPTY_STATE;
  private listeners = new Set<() => void>();
  private socket: WebSocket | null = null;
  private watchdog: ReturnType<typeof setTimeout> | undefined;
  private retry: ReturnType<typeof setTimeout> | undefined;
  private retryDelay = RETRY_MIN_MS;
  private stopped = true;

  constructor(private readonly url: string) {}

  getState = (): StationState => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  start(): void {
    this.stopped = false;
    this.open();
  }

  stop(): void {
    this.stopped = true;
    clearTimeout(this.watchdog);
    clearTimeout(this.retry);
    this.drop();
  }

  private set(patch: Partial<StationState>): void {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
  }

  private open(): void {
    const socket = new WebSocket(this.url);
    this.socket = socket;
    socket.onmessage = (event: MessageEvent<string>) => {
      this.retryDelay = RETRY_MIN_MS;
      this.armWatchdog();
      const message = JSON.parse(event.data) as StreamMessage;
      // The alarm list is only sent when an alarm changes state, but the values
      // in it have to keep moving, so they are refreshed from the tags.
      const alarms = (message.alarms ?? this.state.alarms).map((alarm) => ({
        ...alarm,
        value: message.tags[alarm.tag]?.v ?? alarm.value,
      }));
      this.set({ ...message, alarms, link: "live" });
    };
    socket.onclose = () => this.reconnect();
    this.armWatchdog();
  }

  /** A half-open connection never fires onclose, so silence counts as a failure too. */
  private armWatchdog(): void {
    clearTimeout(this.watchdog);
    this.watchdog = setTimeout(() => this.reconnect(), STALE_AFTER_MS);
  }

  private drop(): void {
    if (!this.socket) return;
    this.socket.onmessage = this.socket.onclose = null;
    this.socket.close();
    this.socket = null;
  }

  private reconnect(): void {
    clearTimeout(this.watchdog);
    this.drop();
    if (this.stopped) return;
    this.set({ link: "lost" });
    clearTimeout(this.retry);
    this.retry = setTimeout(() => this.open(), this.retryDelay);
    this.retryDelay = Math.min(this.retryDelay * 2, RETRY_MAX_MS);
  }
}

function streamUrl(): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/ws/tags`;
}

export function useStation(): StationState {
  const [stream] = useState(() => new StationStream(streamUrl()));
  useEffect(() => {
    stream.start();
    return () => stream.stop();
  }, [stream]);
  return useSyncExternalStore(stream.subscribe, stream.getState);
}
