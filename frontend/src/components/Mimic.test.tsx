import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { INFO, makeAlarm, makeState } from "../test/fixtures";
import { levelY, Mimic } from "./Mimic";

const show = (state = makeState(), onSelectLoop = vi.fn()) =>
  render(<Mimic state={state} info={INFO} selectedLoop="PIC-201" onSelectLoop={onSelectLoop} />);

describe("Mimic", () => {
  it("fills the tank in proportion to the level", () => {
    const { rerender } = show(makeState({ TANK_01_LEVEL: 25 }));
    const fill = screen.getByTestId("tank-fill");
    expect(Number(fill.getAttribute("height"))).toBeCloseTo(210 * 0.25);
    rerender(
      <Mimic state={makeState({ TANK_01_LEVEL: 75 })} info={INFO} selectedLoop="" onSelectLoop={vi.fn()} />,
    );
    expect(Number(fill.getAttribute("height"))).toBeCloseTo(210 * 0.75);
    expect(levelY(150)).toBe(levelY(100));
  });

  it("shows a stopped pump as stopped", () => {
    const { container, rerender } = show();
    const running = () => container.querySelectorAll('.impeller[data-running="true"]').length;
    expect(running()).toBe(1);
    rerender(
      <Mimic state={makeState({ PUMP_A_RPM: 0 })} info={INFO} selectedLoop="" onSelectLoop={vi.fn()} />,
    );
    expect(running()).toBe(0);
  });

  it("uses alarm colour only for abnormal tags", () => {
    const alarm = makeAlarm();
    const { container, rerender } = show(makeState({}, { alarms: [alarm] }));
    expect(container.querySelector(".mark, .priority")).toBeNull();
    const active = makeState({}, { alarms: [{ ...alarm, state: "UNACK_ACTIVE" }] });
    rerender(<Mimic state={active} info={INFO} selectedLoop="" onSelectLoop={vi.fn()} />);
    expect(container.querySelectorAll(".mark-critical")).toHaveLength(1);
    expect(container.querySelector(".priority")).toHaveClass("flashing");
  });

  it("marks the picture as stale when the link is lost", () => {
    show(makeState({}, { link: "lost" }));
    expect(screen.getByLabelText("Process mimic")).toHaveAttribute("data-stale", "true");
  });

  it("opens a controller by mouse and keyboard", async () => {
    const select = vi.fn();
    show(makeState(), select);
    const bubble = screen.getByRole("button", { name: "Open controller LIC-101" });
    await userEvent.click(bubble);
    bubble.focus();
    await userEvent.keyboard("{Enter}");
    expect(select.mock.calls).toEqual([["LIC-101"], ["LIC-101"]]);
  });
});
