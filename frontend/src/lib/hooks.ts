import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { ApiError } from "./api";

/** Runs an operator action and keeps its busy and error state for the button that started it. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = useCallback(async (action: () => Promise<unknown>): Promise<boolean> => {
    setBusy(true);
    setError(null);
    try {
      await action();
      return true;
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Something went wrong.");
      return false;
    } finally {
      setBusy(false);
    }
  }, []);

  const clearError = useCallback(() => setError(null), []);
  return { busy, error, run, clearError };
}

/** Calls ``load`` now and then every ``intervalMs``, waiting for each call to finish. */
export function usePolling<T>(load: () => Promise<T>, intervalMs: number): T | null {
  const [data, setData] = useState<T | null>(null);
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const next = await load();
        if (!cancelled) setData(next);
      } catch {
        // Keep the last good data; the header already reports a lost link.
      }
      if (!cancelled) timer = setTimeout(tick, intervalMs);
    };
    void tick();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [load, intervalMs]);
  return data;
}

export function useWidth(ref: RefObject<Element | null>, fallback: number): number {
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    if (!ref.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry && entry.contentRect.width > 0) setWidth(entry.contentRect.width);
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [ref]);
  return width;
}

/**
 * Advances a phase at ``rate`` units per second and hands it to ``apply`` on every frame.
 *
 * CSS animations restart when their duration changes, so equipment whose speed
 * follows a live tag would jump twice a second. Integrating the rate does not.
 */
export function usePhase(rate: number, apply: (phase: number) => void): void {
  const live = useRef({ rate, apply });
  live.current = { rate, apply };
  useEffect(() => {
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    let phase = 0;
    let last = performance.now();
    let frame = requestAnimationFrame(function step(now) {
      phase += (live.current.rate * Math.min(now - last, 100)) / 1000;
      last = now;
      live.current.apply(phase);
      frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, []);
}
