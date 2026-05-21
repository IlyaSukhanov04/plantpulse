import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { makeAlarm, stubFetch } from "../test/fixtures";
import { AlarmBanner } from "./AlarmBanner";
import { AlarmPanel } from "./AlarmPanel";

const active = makeAlarm({ state: "UNACK_ACTIVE", value: 921.4, active_since: 1000 });
const acked = makeAlarm({
  tag: "FLOW_RATE_LPM",
  kind: "LO",
  priority: "low",
  message: "Export flow low",
  state: "ACK_ACTIVE",
  acked_by: "OP-02",
  ack_note: "expected",
  active_since: 990,
});

describe("AlarmBanner", () => {
  it("is quiet when nothing is wrong", () => {
    render(<AlarmBanner alarms={[makeAlarm()]} operator="OP-01" />);
    expect(screen.getByText("No active alarms")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: "Acknowledge all" })).toBeDisabled();
  });

  it("announces the first alarm and acknowledges the waiting ones", async () => {
    const calls = stubFetch();
    render(<AlarmBanner alarms={[active, acked]} operator="OP-01" />);
    expect(screen.getByRole("alert")).toHaveTextContent("Line pressure high-high");
    expect(screen.getByRole("alert")).toHaveTextContent("921.4 kPa, limit 850");
    await userEvent.click(screen.getByRole("button", { name: "Acknowledge all (1)" }));
    expect(calls).toEqual([
      { method: "POST", path: "/api/alarms/ack-all", body: { operator: "OP-01" } },
    ]);
  });
});

describe("AlarmPanel", () => {
  const show = (alarms = [active, acked], operator = "OP-01") =>
    render(<AlarmPanel alarms={alarms} operator={operator} now={2000} />);

  it("offers acknowledgment only where it is due", () => {
    show();
    const row = (text: string) => screen.getByText(text).closest("tr")!;
    expect(within(row("Line pressure high-high")).getByText("Acknowledge")).toBeInTheDocument();
    expect(within(row("Export flow low")).queryByText("Acknowledge")).toBeNull();
    expect(row("Export flow low")).toHaveTextContent("OP-02: expected");
  });

  it("acknowledges with operator and note", async () => {
    const calls = stubFetch();
    show();
    await userEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
    expect(screen.getByText("Lower the setpoint.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Note (optional)"), "on it{Enter}");
    expect(calls).toEqual([
      {
        method: "POST",
        path: "/api/alarms/LINE_PRESSURE_KPA.HIHI/ack",
        body: { operator: "OP-01", note: "on it" },
      },
    ]);
    expect(screen.queryByLabelText("Note (optional)")).toBeNull();
  });

  it("keeps the form open and shows why an action failed", async () => {
    stubFetch(409, { detail: "nothing to acknowledge" });
    show();
    await userEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
    await userEvent.click(screen.getByRole("button", { name: "Acknowledge as OP-01" }));
    expect(screen.getByRole("alert")).toHaveTextContent("nothing to acknowledge");
  });

  it("will not act without an operator", async () => {
    show([active], " ");
    await userEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
    expect(screen.getByRole("button", { name: /Acknowledge as/ })).toBeDisabled();
  });

  it("shelves with a reason and a duration", async () => {
    const calls = stubFetch();
    show([active]);
    await userEvent.click(screen.getByRole("button", { name: "Shelve" }));
    await userEvent.type(screen.getByLabelText("Reason"), "calibration");
    await userEvent.selectOptions(screen.getByLabelText("For"), "1 h");
    await userEvent.click(screen.getByRole("button", { name: "Shelve as OP-01" }));
    expect(calls[0]?.body).toEqual({ operator: "OP-01", note: "calibration", duration_s: 3600 });
  });

  it("lists shelved alarms with the time left", async () => {
    const shelved = makeAlarm({ shelved_until: 2090, shelved_by: "OP-02", shelve_reason: "test" });
    show([shelved]);
    await userEvent.click(screen.getByRole("tab", { name: "Shelved (1)" }));
    expect(screen.getByText("1 min 30 s")).toBeInTheDocument();
  });

  it("sends only the settings that were edited", async () => {
    const calls = stubFetch();
    show([makeAlarm()]);
    await userEvent.click(screen.getByRole("tab", { name: "Settings" }));
    const limit = screen.getByLabelText("Line pressure high-high limit");
    await userEvent.clear(limit);
    await userEvent.type(limit, "860");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(calls[0]).toEqual({
      method: "PATCH",
      path: "/api/alarms/LINE_PRESSURE_KPA.HIHI/config",
      body: { operator: "OP-01", setpoint: 860 },
    });
  });
});
