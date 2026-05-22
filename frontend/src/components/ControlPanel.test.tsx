import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { INFO, makeState, PIC_201, stubFetch } from "../test/fixtures";
import type { StationState } from "../lib/stream";
import { ControlPanel } from "./ControlPanel";
import { FaultDrawer } from "./FaultDrawer";

const panel = (state: StationState) => (
  <ControlPanel
    state={state}
    loops={[PIC_201]}
    info={INFO}
    operator="OP-01"
    selected="PIC-201"
    onSelect={vi.fn()}
  />
);

describe("ControlPanel", () => {
  it("writes a setpoint", async () => {
    const calls = stubFetch();
    render(panel(makeState()));
    const field = screen.getByLabelText(/Setpoint/);
    await userEvent.clear(field);
    await userEvent.type(field, "650{Enter}");
    expect(calls).toEqual([
      {
        method: "POST",
        path: "/api/tags/LINE_PRESSURE_SP/write",
        body: { value: 650, operator: "OP-01" },
      },
    ]);
  });

  it("does not overwrite a value while it is being typed", async () => {
    const { rerender } = render(panel(makeState()));
    const field = screen.getByLabelText(/Setpoint/);
    await userEvent.clear(field);
    await userEvent.type(field, "65");
    rerender(panel(makeState({ LINE_PRESSURE_SP: 700 })));
    expect(field).toHaveValue(65);
    await userEvent.keyboard("{Escape}");
    expect(field).toHaveValue(700);
  });

  it("locks the output in AUTO and unlocks it in MANUAL", () => {
    const { rerender } = render(panel(makeState()));
    expect(screen.getByLabelText(/Output/)).toBeDisabled();
    rerender(panel(makeState({ PIC_201_MODE: 0 })));
    expect(screen.getByLabelText(/Output/)).toBeEnabled();
  });

  it("blocks writes while the link is lost", () => {
    render(panel(makeState({}, { link: "lost" })));
    expect(screen.getByLabelText(/Setpoint/)).toBeDisabled();
  });

  it("needs two presses to trip the station", async () => {
    const calls = stubFetch();
    render(panel(makeState()));
    await userEvent.click(screen.getByRole("button", { name: "Trip station" }));
    expect(calls).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Press again to trip" }));
    expect(calls[0]?.path).toBe("/api/esd/trip");
  });

  it("explains why a reset is blocked", () => {
    const esd = {
      tripped: true,
      cause: "MOTOR_TEMP_C >= 105",
      since: 1000,
      reset_blockers: ["MOTOR_TEMP_C must be below 90"],
    };
    render(panel(makeState({}, { esd })));
    expect(screen.getByText(/Reset is blocked: MOTOR_TEMP_C must be below 90/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reset ESD" })).toBeDisabled();
  });
});

describe("FaultDrawer", () => {
  const fault = {
    type: "sensor_drift",
    label: "Sensor drift",
    description: "",
    active: false,
    severity: null,
    target: null,
    injected_at: null,
    expires_at: null,
    intensity: 0,
  };

  it("injects a drift on the chosen transmitter", async () => {
    const calls = stubFetch(200, []);
    render(<FaultDrawer faults={[fault]} info={INFO} operator="OP-01" onClose={vi.fn()} />);
    await userEvent.selectOptions(screen.getByLabelText("Transmitter"), "LINE_PRESSURE_KPA");
    await userEvent.click(screen.getByRole("button", { name: "Inject" }));
    expect(calls[0]).toEqual({
      method: "POST",
      path: "/api/faults/sensor_drift",
      body: { operator: "OP-01", severity: 0.85, target: "LINE_PRESSURE_KPA" },
    });
  });

  it("closes on Escape", async () => {
    const close = vi.fn();
    render(<FaultDrawer faults={[]} info={INFO} operator="OP-01" onClose={close} />);
    await userEvent.keyboard("{Escape}");
    expect(close).toHaveBeenCalledOnce();
  });
});
