import { useCallback, useEffect, useState } from "react";
import { AlarmBanner } from "./components/AlarmBanner";
import { AlarmPanel } from "./components/AlarmPanel";
import { ControlPanel } from "./components/ControlPanel";
import { FaultDrawer } from "./components/FaultDrawer";
import { Header } from "./components/Header";
import { Mimic } from "./components/Mimic";
import { TrendPanel } from "./components/TrendPanel";
import { api } from "./lib/api";
import { useStation } from "./lib/stream";
import type { Loop, TagInfo } from "./types";

const OPERATOR_KEY = "plantpulse.operator";

/** Tag and loop definitions only change with the backend, so load them once per connection. */
function useCatalogue(live: boolean) {
  const [info, setInfo] = useState<Record<string, TagInfo>>({});
  const [loops, setLoops] = useState<Loop[]>([]);
  useEffect(() => {
    if (!live) return;
    let cancelled = false;
    Promise.all([api.tags(), api.loops()])
      .then(([tags, nextLoops]) => {
        if (cancelled) return;
        setInfo(Object.fromEntries(tags.map((tag) => [tag.name, tag])));
        setLoops(nextLoops);
      })
      .catch(() => {}); // retried when the stream reconnects
    return () => {
      cancelled = true;
    };
  }, [live]);
  return { info, loops };
}

export function App() {
  const state = useStation();
  const { info, loops } = useCatalogue(state.link === "live");
  const [operator, setOperator] = useState(() => localStorage.getItem(OPERATOR_KEY) ?? "OP-01");
  const [loop, setLoop] = useState("PIC-201");
  const [faultsOpen, setFaultsOpen] = useState(false);
  const closeFaults = useCallback(() => setFaultsOpen(false), []);

  useEffect(() => localStorage.setItem(OPERATOR_KEY, operator), [operator]);

  return (
    <div className="app">
      <Header
        link={state.link}
        ts={state.ts}
        operator={operator}
        onOperatorChange={setOperator}
        activeFaults={state.faults.filter((fault) => fault.active).length}
        faultsOpen={faultsOpen}
        onToggleFaults={() => setFaultsOpen((open) => !open)}
      />
      <AlarmBanner alarms={state.alarms} operator={operator} />
      <main>
        <Mimic state={state} info={info} selectedLoop={loop} onSelectLoop={setLoop} />
        {faultsOpen ? (
          <FaultDrawer faults={state.faults} info={info} operator={operator} onClose={closeFaults} />
        ) : (
          <ControlPanel
            state={state}
            loops={loops}
            info={info}
            operator={operator}
            selected={loop}
            onSelect={setLoop}
          />
        )}
        <TrendPanel info={info} alarms={state.alarms} />
        <AlarmPanel alarms={state.alarms} operator={operator} now={state.ts} />
      </main>
    </div>
  );
}
