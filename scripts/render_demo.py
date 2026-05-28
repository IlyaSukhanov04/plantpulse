"""Render docs/demo.gif from a real simulator run.

The numbers, the trend and the alarm states come from the same PLC and alarm
engine the server uses; only the drawing is done here with Pillow. The story:
the tank fills towards a new setpoint, a surge packs the export line, the
high-high pressure alarm flashes, the operator acknowledges it, and the plant
recovers.

    pip install pillow
    (cd frontend && npm install)      # for the typeface
    python scripts/render_demo.py
"""

from __future__ import annotations

import math
import sys
from collections import deque
from functools import cache
from pathlib import Path
from typing import Deque, Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from plantpulse.alarms import AlarmEngine, AlarmState  # noqa: E402
from plantpulse.alarms.defaults import default_alarms  # noqa: E402
from plantpulse.sim.faults import FaultManager, FaultType  # noqa: E402
from plantpulse.sim.plc import PLC  # noqa: E402
from plantpulse.tags import TagDatabase  # noqa: E402

FONTS = ROOT / "frontend/node_modules/@fontsource/ibm-plex-sans-condensed/files"
OUT = ROOT / "docs" / "demo.gif"

SIZE = (920, 500)
SCALE = 2  # supersampling
FRAMES = 132
FRAME_MS = 80
SCANS_PER_FRAME = 4  # 0.4 s of plant time per frame, so the clip runs at 5x
CLOCK_START = 14 * 3600 + 32 * 60

FAULT_ON, FAULT_OFF = 28, 76
CURSOR_IN, CLICK, CLOSE = 52, 66, 72
OPERATOR = "OP-01"
HIHI = "LINE_PRESSURE_KPA.HIHI"

BG, PANEL, RAISED, EDGE = "#1f252a", "#272e34", "#333c44", "#414c55"
PIPE, STEEL, MUTED = "#64727d", "#8b99a3", "#9aa7b1"
TEXT, BRIGHT, FILL, RUNNING = "#ccd4da", "#f0f3f5", "#55707f", "#7d8b95"
PRIORITY = {"critical": "#ff5252", "high": "#ff9d3d", "medium": "#f0d648", "low": "#c79bf2"}
RANKS = list(PRIORITY)
STATE_TEXT = {
    AlarmState.UNACK_ACTIVE: "Active, unacknowledged",
    AlarmState.ACK_ACTIVE: f"Active, acknowledged by {OPERATOR}",
    AlarmState.UNACK_CLEARED: "Cleared, unacknowledged",
}

Point = Tuple[float, float]


@cache
def font(size: float, weight: int = 400) -> ImageFont.FreeTypeFont:
    path = FONTS / f"ibm-plex-sans-condensed-latin-{weight}-normal.woff"
    return ImageFont.truetype(str(path), round(size * SCALE))


def mix(a: str, b: str, t: float) -> str:
    pairs = zip(bytes.fromhex(a[1:]), bytes.fromhex(b[1:]))
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in pairs)


class Canvas:
    """ImageDraw in logical pixels."""

    def __init__(self) -> None:
        self.image = Image.new("RGB", (SIZE[0] * SCALE, SIZE[1] * SCALE), BG)
        self._draw = ImageDraw.Draw(self.image)

    @staticmethod
    def _s(points: List[Point]) -> List[Point]:
        return [(x * SCALE, y * SCALE) for x, y in points]

    def text(self, x, y, value, size=12.0, fill=TEXT, weight=400, anchor="ls") -> float:
        face = font(size, weight)
        self._draw.text((x * SCALE, y * SCALE), value, fill=fill, font=face, anchor=anchor)
        return x + face.getlength(value) / SCALE

    def box(self, x, y, w, h, fill=None, outline=None, width=1.0, radius=3.0) -> None:
        corners = self._s([(x, y), (x + w, y + h)])
        stroke = round(width * SCALE) if outline else 0
        self._draw.rounded_rectangle(corners, radius * SCALE, fill, outline, stroke)

    def line(self, points, fill, width=1.0) -> None:
        self._draw.line(self._s(points), fill, round(width * SCALE), joint="curve")

    def shape(self, points, fill=None, outline=None, width=1.0) -> None:
        if fill:
            self._draw.polygon(self._s(points), fill)
        if outline:
            self.line([*points, points[0], points[1]], outline, width)

    def circle(self, x, y, r, fill=None, outline=None, width=1.0) -> None:
        corners = self._s([(x - r, y - r), (x + r, y + r)])
        self._draw.ellipse(corners, fill, outline, round(width * SCALE))

    def dashes(self, points: List[Point], phase: float, on: float, period: float, fill, width):
        """Dashes that stay continuous around corners."""
        travelled = -(phase % period)
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            length = math.hypot(x1 - x0, y1 - y0)
            start = travelled
            while start < length:
                a, b = max(start, 0.0), min(start + on, length)
                if b > a:
                    ends = [
                        (x0 + (x1 - x0) * d / length, y0 + (y1 - y0) * d / length) for d in (a, b)
                    ]
                    self.line(ends, fill, width)
                start += period
            travelled = start - period - length if start - period + on > length else start - length

    def finish(self) -> Image.Image:
        return self.image.resize(SIZE, Image.LANCZOS)


class Run:
    """The simulated station plus what has to be remembered between frames."""

    def __init__(self) -> None:
        self.tags = TagDatabase()
        self.faults = FaultManager()
        self.plc = PLC(self.tags, self.faults, seed=11)
        self.alarms = AlarmEngine(default_alarms())
        self.now = 0.0
        self.trend: Deque[Dict[str, float]] = deque(maxlen=600)
        self.phase = {"in": 0.0, "out": 0.0, "gas": 0.0, "pump": 0.0, "comp": 0.0}
        self.plc.process.state.level_pct = 41.0
        self.plc.write("TANK_01_LEVEL_SP", 41)
        self.scan(1200)
        self.plc.write("TANK_01_LEVEL_SP", 62)

    def scan(self, count: int) -> None:
        for _ in range(count):
            self.now += 0.1
            self.plc.scan(0.1, self.now)
            self.alarms.evaluate(self.tags, self.now)
            self.trend.append({name: s.value for name, s in self.tags.snapshot().items()})

    def __getitem__(self, tag: str) -> float:
        return self.tags.value(tag)

    def advance(self) -> None:
        self.scan(SCANS_PER_FRAME)
        self.phase["in"] += self["INLET_FLOW_LPM"] / 420
        self.phase["out"] += self["FLOW_RATE_LPM"] / 420
        self.phase["gas"] += self["COMP_K1_SPEED"] / 18
        self.phase["pump"] += self["PUMP_A_RPM"] / 2950 * 23
        self.phase["comp"] += self["COMP_K1_SPEED"] / 50 * 13

    def clock(self, ts: float) -> str:
        s = int(CLOCK_START + ts)
        return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"


def symbol(c: Canvas, x, y, size, priority, dim=False, hollow=False, back=PANEL) -> None:
    colour = mix(back, PRIORITY[priority], 0.25) if dim else PRIORITY[priority]
    fill = None if hollow else colour
    r = size / 2
    if priority == "critical":
        c.box(x - r, y - r, size, size, fill, colour, 1.2, 1)
    elif priority == "high":
        c.shape([(x, y - r), (x + r, y + r), (x - r, y + r)], fill, colour, 1.2)
    elif priority == "medium":
        c.shape([(x, y - r), (x + r, y), (x, y + r), (x - r, y)], fill, colour, 1.2)
    else:
        c.circle(x, y, r, fill, colour, 1.2)
    drop = size * (0.16 if priority == "high" else 0.02)
    ink = colour if hollow else "#14181b"
    c.text(x, y + drop, str(RANKS.index(priority) + 1), size * 0.66, ink, 600, "mm")


def button(c: Canvas, x, y, w, h, label, pressed=False, enabled=True) -> None:
    c.box(x, y, w, h, TEXT if pressed else RAISED, EDGE)
    ink = BG if pressed else TEXT if enabled else mix(PANEL, TEXT, 0.45)
    c.text(x + w / 2, y + h / 2, label, 11.5, ink, 500, "mm")


def readout(c: Canvas, run: Run, x, y, label, tag, flash_dim, gauge=False) -> None:
    definition = run.tags.definition(tag)
    marks = [i for i in run.alarms.annunciated() if run.alarms.config(i).tag == tag]
    if marks:
        config, status = run.alarms.config(marks[0]), run.alarms.status(marks[0])
        waiting = status.state is not AlarmState.ACK_ACTIVE
        c.box(x - 6, y - 13, 98, 48 if gauge else 40, BG, PRIORITY[config.priority.value], 1.6)
        cleared = status.state is AlarmState.UNACK_CLEARED
        dim = waiting and flash_dim
        symbol(c, x + 80, y + 14, 13, config.priority.value, dim, cleared, BG)
    c.text(x, y, label, 11.5, MUTED)
    end = c.text(x, y + 20, f"{run[tag]:.{definition.decimals}f}", 19, BRIGHT, 500)
    c.text(end + 4, y + 20, definition.unit, 11, MUTED)
    if gauge:
        c.box(x, y + 26, 84, 4, RAISED, radius=0)
        c.box(x, y + 26, max(84 * run[tag] / definition.hi, 0.6), 4, STEEL, radius=0)


def pipe(c: Canvas, points: List[Point], phase: float, flow: float) -> None:
    c.line(points, PIPE, 5)
    if flow > 5:
        c.dashes(points, -phase, 5, 13, "#a9b6bf", 1.6)


def valve(c: Canvas, x, y, is_open: bool) -> None:
    c.line([(x, y), (x, y - 13)], STEEL, 1.6)
    c.line([(x - 7, y - 13), (x + 7, y - 13)], STEEL, 1.6)
    for side in (-1, 1):
        wing = [(x, y), (x + 14 * side, y - 9), (x + 14 * side, y + 9)]
        c.shape(wing, RUNNING if is_open else PANEL, STEEL, 1.4)


def blades(c: Canvas, x, y, r, count, angle, curved) -> None:
    for blade in range(count):
        points = []
        for step in range(9):
            t = step / 8
            bend = 0.95 * math.sin(t * math.pi * 0.6) if curved else 0
            a = math.radians(angle + blade * 360 / count) + bend
            d = r * (0.14 + 0.66 * t)
            points.append((x + d * math.sin(a), y - d * math.cos(a)))
        c.line(points, BG, 2.2)


def draw_mimic(c: Canvas, run: Run, dim: bool) -> None:
    ox, oy = 8, 74
    c.box(ox, oy, 640, 296, PANEL)

    def at(*points: Point) -> List[Point]:
        return [(ox + x, oy + y) for x, y in points]

    inflow, outflow, gas = run["INLET_FLOW_LPM"], run["FLOW_RATE_LPM"], run["COMP_K1_SPEED"] * 24
    phase = run.phase
    pipe(c, at((0, 116), (32, 116)), phase["in"], inflow)
    pipe(c, at((122, 92), (122, 34), (232, 34)), phase["gas"], gas)
    pipe(c, at((268, 34), (640, 34)), phase["gas"], gas)
    pipe(c, at((88, 140), (88, 188), (160, 188)), phase["in"], inflow)
    pipe(c, at((188, 188), (218, 188), (218, 72), (294, 72), (294, 92)), phase["in"], inflow)
    pipe(c, at((294, 238), (294, 262), (412, 262)), phase["out"], outflow)
    pipe(c, at((432, 242), (432, 188), (562, 188)), phase["out"], outflow)
    pipe(c, at((590, 188), (640, 188)), phase["out"], outflow)

    # V-100, K-1 and the inlet valve
    c.box(ox + 32, oy + 92, 114, 48, BG, STEEL, 1.6, 24)
    c.text(ox + 89, oy + 116, "V-100", 12, TEXT, 600, "mm")
    c.circle(ox + 250, oy + 34, 18, RUNNING, STEEL, 1.6)
    blades(c, ox + 250, oy + 34, 18, 4, phase["comp"], False)
    c.text(ox + 274, oy + 24, "K-1", 12, TEXT, 600)
    c.text(ox + 632, oy + 24, "Gas export", 11.5, MUTED, anchor="rs")
    valve(c, ox + 174, oy + 188, run["VALVE_INLET_POS"] > 2)
    c.text(ox + 166, oy + 212, "FCV-101", 12, TEXT, 600, "rs")

    # TANK-01
    x, y, w, h = ox + 244, oy + 92, 100, 146
    c.box(x, y, w, h, BG, STEEL, 1.8, 4)
    top = y + h * (1 - run["TANK_01_LEVEL"] / 100)
    c.box(x + 2, top, w - 4, y + h - top - 2, FILL, radius=1)
    for kind in ("HIHI", "HI", "LO", "LOLO"):
        mark = y + h * (1 - run.alarms.config(f"TANK_01_LEVEL.{kind}").setpoint / 100)
        c.line([(x + w, mark), (x + w + 7, mark)], MUTED, 1.2)
    sp = y + h * (1 - run["TANK_01_LEVEL_SP"] / 100)
    c.shape([(x + w + 2, sp), (x + w + 11, sp - 5), (x + w + 11, sp + 5)], BRIGHT)
    c.text(x - 6, y + h + 14, "TANK-01", 12, TEXT, 600, "rs")

    # P-A and the export block valve
    px, py = ox + 432, oy + 262
    c.shape([(px - 11, py + 14), (px - 17, py + 26), (px + 17, py + 26), (px + 11, py + 14)], BG)
    c.line([(px - 11, py + 14), (px - 17, py + 26), (px + 17, py + 26), (px + 11, py + 14)], STEEL)
    c.circle(px, py, 21, RUNNING, STEEL, 1.6)
    blades(c, px, py, 21, 5, phase["pump"], True)
    c.text(px - 26, py + 25, "P-A", 12, TEXT, 600, "rs")
    valve(c, ox + 576, oy + 188, True)
    c.text(ox + 632, oy + 212, "Liquid export", 11.5, MUTED, anchor="rs")

    readout(c, run, ox + 18, oy + 60, "Separator pressure", "SEP_PRESSURE_KPA", dim)
    readout(c, run, ox + 100, oy + 234, "Valve position", "VALVE_INLET_POS", dim)
    readout(c, run, ox + 18, oy + 234, "Inlet flow", "INLET_FLOW_LPM", dim)
    readout(c, run, ox + 366, oy + 90, "Level", "TANK_01_LEVEL", dim, gauge=True)
    readout(c, run, ox + 446, oy + 135, "Line pressure", "LINE_PRESSURE_KPA", dim, gauge=True)
    readout(c, run, ox + 549, oy + 135, "Export flow", "FLOW_RATE_LPM", dim, gauge=True)
    readout(c, run, ox + 466, oy + 234, "Pump speed", "PUMP_A_RPM", dim, gauge=True)
    readout(c, run, ox + 566, oy + 234, "Motor temp", "MOTOR_TEMP_C", dim)


LANES = [
    ("Line pressure", "LINE_PRESSURE_KPA", 320.0, 980.0),
    ("Tank level", "TANK_01_LEVEL", 36.0, 64.0),
    ("Export flow", "FLOW_RATE_LPM", -80.0, 1400.0),
]


def draw_trends(c: Canvas, run: Run) -> None:
    x, y, w = 656, 74, 256
    c.box(x, y, w, 296, PANEL)
    c.text(x + 10, y + 19, "Trend", 13, TEXT, 600)
    c.text(x + w - 10, y + 19, "last 60 s", 11.5, MUTED, anchor="rs")
    for index, (label, tag, lo, hi) in enumerate(LANES):
        top = y + 28 + index * 89
        px, pw, py, ph = x + 10, w - 20, top + 18, 66
        definition = run.tags.definition(tag)
        c.text(px, top + 13, label, 12, TEXT)
        end = font(11).getlength(definition.unit) / SCALE
        c.text(px + pw, top + 13, definition.unit, 11, MUTED, anchor="rs")
        value = f"{run[tag]:.{definition.decimals}f}"
        c.text(px + pw - end - 4, top + 13, value, 12.5, BRIGHT, 600, "rs")
        c.box(px, py, pw, ph, BG, radius=0)

        def to_y(v: float, py=py, ph=ph, lo=lo, hi=hi) -> float:
            return py + ph * (1 - min(max((v - lo) / (hi - lo), 0), 1))

        for config in run.alarms.configs:
            if config.tag == tag and lo < config.setpoint < hi:
                live = run.alarms.status(config.id).state is not AlarmState.NORMAL
                colour = PRIORITY[config.priority.value] if live else EDGE
                level = to_y(config.setpoint)
                c.dashes([(px, level), (px + pw, level)], 0, 4, 8, colour, 1)
        samples = list(run.trend)[::3]
        step = pw / (len(samples) - 1)
        c.line([(px + i * step, to_y(s[tag])) for i, s in enumerate(samples)], "#dbe3e8", 1.6)


def draw_header(c: Canvas, run: Run, dim: bool) -> None:
    c.box(0, 0, SIZE[0], 30, PANEL, radius=0)
    end = c.text(12, 20, "plantpulse", 15, BRIGHT, 600)
    c.text(end + 8, 20, "Export station 01", 13, MUTED)
    c.text(908, 20, f"Operator {OPERATOR}", 12, MUTED, anchor="rs")
    c.text(806, 20, run.clock(run.now), 13.5, BRIGHT, anchor="rs")
    c.text(742, 20, "Live", 12, MUTED, anchor="rs")

    listed = run.alarms.annunciated()
    if not listed:
        c.box(0, 30, SIZE[0], 36, BG, radius=0)
        c.line([(0, 31), (920, 31)], EDGE, 1.5)
        c.line([(0, 65), (920, 65)], EDGE, 1.5)
        c.text(12, 53, "No active alarms", 13, MUTED)
        return
    config, status = run.alarms.config(listed[0]), run.alarms.status(listed[0])
    waiting = status.state is not AlarmState.ACK_ACTIVE
    colour = PRIORITY[config.priority.value]
    back = mix(BG, colour, 0.24) if waiting else BG
    c.box(0, 30, SIZE[0], 36, back, radius=0)
    for y in (31, 65):
        c.line([(0, y), (920, y)], colour if waiting else EDGE, 1.5)
    cleared = status.state is AlarmState.UNACK_CLEARED
    symbol(c, 22, 48, 17, config.priority.value, waiting and dim, cleared, back)
    name = "HI-HI PRESSURE" if config.id == HIHI else config.message
    end = c.text(40, 53.5, name, 16, BRIGHT, 600)
    end = c.text(end + 12, 53, config.tag, 12, MUTED)
    unit = run.tags.definition(config.tag).unit
    detail = f"{status.value:.0f} {unit}, limit {config.setpoint:g}"
    c.text(end + 12, 53, detail, 13, TEXT)
    x = 746
    for priority in RANKS:
        count = sum(run.alarms.config(i).priority.value == priority for i in listed)
        shade = priority if count else None
        if shade:
            symbol(c, x, 48, 12, priority, back=back)
        else:
            c.circle(x, 48, 3, EDGE)
        c.text(x + 11, 52.5, str(count), 12.5, BRIGHT if count else MUTED)
        x += 42


COLUMNS = [18, 46, 108, 296, 372, 462]


def draw_alarms(c: Canvas, run: Run, dim: bool, pressed: bool, note: bool) -> None:
    x, y = 8, 378
    c.box(x, y, 904, 114, PANEL)
    for column, title in zip(COLUMNS[1:], ("Time", "Alarm", "Limit", "Value", "State")):
        c.text(x + column, y + 18, title, 11.5, MUTED)
    c.line([(x + 8, y + 26), (x + 896, y + 26)], RAISED)
    listed = run.alarms.annunciated()
    if not listed:
        c.text(x + 46, y + 50, "No active alarms.", 12.5, MUTED)
        return
    # Fixed row order, so the button does not move away from the cursor.
    listed = sorted(listed, key=lambda i: run.alarms.config(i).priority.rank)[:3]
    for row, alarm_id in enumerate(listed):
        config, status = run.alarms.config(alarm_id), run.alarms.status(alarm_id)
        waiting = status.state is not AlarmState.ACK_ACTIVE
        ink, weight = (BRIGHT, 500) if waiting else (TEXT, 400)
        base = y + 44 + row * 28
        cleared = status.state is AlarmState.UNACK_CLEARED
        symbol(c, x + 22, base - 4, 14, config.priority.value, waiting and dim, cleared)
        kind = {"HIHI": "HI-HI", "LOLO": "LO-LO"}.get(config.kind.value, config.kind.value)
        unit = run.tags.definition(config.tag).unit
        cells = (
            run.clock(status.active_since or 0),
            config.message,
            f"{kind} {config.setpoint:g}",
            f"{status.value:.0f} {unit}",
            STATE_TEXT[status.state],
        )
        for column, value in zip(COLUMNS[1:], cells):
            c.text(x + column, base, value, 12.5, ink, weight)
        if waiting:
            button(c, x + 802, base - 15, 90, 22, "Acknowledge", pressed and row == 0)
        elif note and alarm_id == HIHI:
            c.text(x + 892, base, "Called receiving station", 12, MUTED, anchor="rs")


def draw_cursor(c: Canvas, frame: int) -> None:
    if not CURSOR_IN <= frame < CLOSE + 10:
        return
    start, target = (640.0, 340.0), (860.0, 418.0)
    t = min((frame - CURSOR_IN) / (CLICK - CURSOR_IN - 3), 1)
    t = t * t * (3 - 2 * t)
    x, y = (a + (b - a) * t for a, b in zip(start, target))
    y += 7 * max(frame - CLICK - 3, 0)  # out of the way once the click is done
    arrow = [(0, 0), (0, 16), (4, 12.5), (6.6, 18.5), (9.2, 17.4), (6.6, 11.6), (11.6, 11.6)]
    c.shape([(x + dx, y + dy) for dx, dy in arrow], "#ffffff", "#14181b", 1)


def render() -> List[Image.Image]:
    run = Run()
    frames = []
    for frame in range(FRAMES):
        if frame == FAULT_ON:
            run.faults.inject(FaultType.PRESSURE_SURGE, 0.85, run.now)
        if frame == FAULT_OFF:
            run.faults.clear(FaultType.PRESSURE_SURGE)
        if frame == CLICK + 2:
            run.alarms.acknowledge(HIHI, OPERATOR, run.now)
        if frame == CLOSE + 4:
            run.alarms.acknowledge_all(OPERATOR, run.now)
        run.advance()
        dim = frame % 12 >= 6
        c = Canvas()
        draw_header(c, run, dim)
        draw_mimic(c, run, dim)
        draw_trends(c, run)
        draw_alarms(c, run, dim, CLICK <= frame < CLICK + 2, frame >= CLICK + 2)
        draw_cursor(c, frame)
        frames.append(c.finish())
    return frames


def shared_palette(frames: List[Image.Image]) -> Image.Image:
    """One palette for the whole clip, so colours do not shimmer between frames."""
    picks = [frames[i] for i in (0, 42, 56, 68, 100)]
    sheet = Image.new("RGB", (SIZE[0], SIZE[1] * len(picks)))
    for index, frame in enumerate(picks):
        sheet.paste(frame, (0, index * SIZE[1]))
    palette = sheet.quantize(200, method=Image.Quantize.MEDIANCUT)
    # Median cut drops colours that cover few pixels, and here those are the
    # alarm colours. Pin them, with the blends that antialiasing produces.
    pinned = [
        mix(back, colour, share)
        for colour in PRIORITY.values()
        for back in (BG, PANEL)
        for share in (1.0, 0.7, 0.45, 0.25)
    ]
    used = palette.getpalette()[: 200 * 3]
    palette.putpalette(used + [v for colour in pinned for v in bytes.fromhex(colour[1:])])
    return palette


def main() -> None:
    frames = render()
    palette = shared_palette(frames)
    indexed = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    OUT.parent.mkdir(exist_ok=True)
    indexed[0].save(
        OUT, save_all=True, append_images=indexed[1:], duration=FRAME_MS, loop=0, optimize=True
    )
    print(f"{OUT}: {len(frames)} frames, {OUT.stat().st_size / 1024:.0f} KiB")


if __name__ == "__main__":
    main()
