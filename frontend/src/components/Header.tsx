import { formatTime } from "../lib/format";
import type { StationState } from "../lib/stream";

interface Props {
  link: StationState["link"];
  ts: number;
  operator: string;
  onOperatorChange: (operator: string) => void;
  activeFaults: number;
  faultsOpen: boolean;
  onToggleFaults: () => void;
}

const LINK_TEXT = {
  live: "Live",
  connecting: "Connecting",
  lost: "Link lost, values are stale",
} as const;

export function Header(props: Props) {
  const { link, ts, operator, onOperatorChange, activeFaults, faultsOpen, onToggleFaults } = props;
  return (
    <header className="header">
      <h1>
        plantpulse <span>Export station 01</span>
      </h1>
      <p className={`link link-${link}`} role="status">
        {LINK_TEXT[link]}
      </p>
      <time className="clock">{ts > 0 ? formatTime(ts) : "--:--:--"}</time>
      <label className="operator">
        Operator
        <input
          value={operator}
          maxLength={40}
          aria-invalid={operator.trim() === ""}
          onChange={(event) => onOperatorChange(event.target.value)}
        />
      </label>
      <button type="button" aria-expanded={faultsOpen} onClick={onToggleFaults}>
        Fault injection{activeFaults > 0 && ` (${activeFaults})`}
      </button>
    </header>
  );
}
