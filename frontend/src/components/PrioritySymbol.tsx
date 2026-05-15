import { useMemo } from "react";
import type { Priority } from "../types";
import { PRIORITIES } from "../lib/format";

const SHAPES: Record<Priority, string> = {
  critical: "M1,1 H19 V19 H1 Z",
  high: "M10,0.5 L20,19 H0 Z",
  medium: "M10,0 L20,10 L10,20 L0,10 Z",
  low: "M10,1 A9,9 0 1 1 9.99,1 Z",
};

const FLASH_MS = 1000; // keep in step with the "flash" animation in styles.css

interface Props {
  priority: Priority;
  /** Flashes until somebody acknowledges the alarm. */
  flashing?: boolean;
  /** Hollow once the condition has cleared. */
  cleared?: boolean;
  size?: number;
  x?: number;
  y?: number;
}

/** Priority is coded by shape and number as well as colour, for colour-blind operators. */
export function PrioritySymbol({ priority, flashing, cleared, size = 18, x, y }: Props) {
  const className = ["priority", `priority-${priority}`, flashing && "flashing", cleared && "cleared"]
    .filter(Boolean)
    .join(" ");
  // Start every flash on the same beat, however late the symbol appeared.
  const animationDelay = useMemo(
    () => (flashing ? `-${Math.round(performance.now() % FLASH_MS)}ms` : undefined),
    [flashing],
  );
  return (
    <svg
      className={className}
      style={{ animationDelay }}
      viewBox="-1 -1 22 22"
      width={size}
      height={size}
      x={x}
      y={y}
      role="img"
      aria-label={`${priority} priority`}
    >
      <path d={SHAPES[priority]} />
      <text x="10" y={priority === "high" ? 16.5 : 14.5} textAnchor="middle">
        {PRIORITIES.indexOf(priority) + 1}
      </text>
    </svg>
  );
}
