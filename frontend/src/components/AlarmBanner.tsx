import { api } from "../lib/api";
import { formatTime, isAnnunciated, needsAck, PRIORITIES } from "../lib/format";
import { useAction } from "../lib/hooks";
import type { Alarm } from "../types";
import { PrioritySymbol } from "./PrioritySymbol";

interface Props {
  alarms: Alarm[];
  operator: string;
}

/** One line that is always visible: the alarm that needs attention first, and the totals. */
export function AlarmBanner({ alarms, operator }: Props) {
  const { busy, error, run } = useAction();
  const listed = alarms.filter(isAnnunciated);
  const waiting = listed.filter(needsAck);
  // The backend already sorts by acknowledgment, priority and age.
  const top = listed[0];

  return (
    <section
      className={`banner ${top && needsAck(top) ? `banner-${top.priority}` : ""}`}
      aria-label="Alarm banner"
    >
      {top ? (
        <p className="banner-top" role="alert">
          <PrioritySymbol
            priority={top.priority}
            flashing={needsAck(top)}
            cleared={top.state === "UNACK_CLEARED"}
            size={22}
          />
          <strong>{top.message}</strong>
          <span className="tag">{top.tag}</span>
          <span>
            {top.kind === "STATE" ? "" : `${top.value.toFixed(1)} ${top.unit}, limit ${top.setpoint}`}
          </span>
          <time>{formatTime(top.active_since)}</time>
          {top.state === "UNACK_CLEARED" && <span>Cleared, not acknowledged</span>}
        </p>
      ) : (
        <p className="banner-top quiet">No active alarms</p>
      )}
      {error && <p className="error">{error}</p>}
      <ul className="counts" aria-label="Alarm counts by priority">
        {PRIORITIES.map((priority) => {
          const count = listed.filter((alarm) => alarm.priority === priority).length;
          return (
            <li key={priority} className={count ? "" : "zero"}>
              <PrioritySymbol priority={priority} size={14} /> {count}
            </li>
          );
        })}
      </ul>
      <button
        type="button"
        disabled={busy || waiting.length === 0 || !operator.trim()}
        onClick={() => run(() => api.acknowledgeAll(operator))}
      >
        Acknowledge all{waiting.length > 0 && ` (${waiting.length})`}
      </button>
    </section>
  );
}
