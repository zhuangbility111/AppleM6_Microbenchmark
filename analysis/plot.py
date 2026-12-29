#!/usr/bin/env python3
"""Draws the curves of a set of runs as SVG files.

    analysis/plot.py OUT_DIR RUN_DIR [RUN_DIR ...]

Filled points are numbers that are ok over all invocations; hollow points show the trend only (unsteady, or the
invocations differ). A figure without data is left out.
"""
import json
import math
import pathlib
import sys

from results import load

ROOT = pathlib.Path(__file__).resolve().parent.parent
INK, MUTED, GRID, SURFACE = "#191919", "#666666", "#e4e4e4", "#ffffff"
COLORS = {"S": "#257de0", "P": "#f47230", "E": "#00b894", "A": "#f2a600"}  # validated order for colour-blind readers
NAMES = {"S": "Super", "P": "Performance", "E": "Efficiency", "A": "all cores"}
FONT = 'font-family="system-ui, -apple-system, Segoe UI, sans-serif"'


class Axis:
    def __init__(self, low, high, start, end, log=False):
        self.low, self.high, self.start, self.end, self.log = low, high, start, end, log

    def at(self, v):
        f = math.log if self.log else float
        return self.start + (f(v) - f(self.low)) / (f(self.high) - f(self.low)) * (self.end - self.start)


def text(x, y, s, size=12, color=MUTED, anchor="start", weight="400"):
    s = s.replace("&", "&amp;").replace("<", "&lt;")
    return f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" text-anchor="{anchor}" font-weight="{weight}">{s}</text>'


def line(x1, y1, x2, y2, color=GRID, width=1, dash=""):
    dash = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" stroke-width="{width}"{dash}/>'


def bytes_label(v):
    for unit, size in (("M", 1 << 20), ("K", 1 << 10)):
        if v >= size:
            return f"{v / size:g}{unit}"
    return f"{v:g}"


def height_at(points, x):
    """Where a line through the points (sorted by x) is at x, None beside its ends."""
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        if x1 <= x <= x2 and x1 < x2:
            return y1 + (x - x1) / (x2 - x1) * (y2 - y1)
    return None


def place_labels(paths, names, clear=11, gap=14):
    """Heights of the labels at the ends of the lines: as near to the end as other lines and labels allow."""
    placed = {}
    for key in sorted(paths, key=lambda k: paths[k][-1][1]):
        ex, ey = paths[key][-1]
        width = 25 + 7 * len(names[key])
        taken = [y for y, (x, w) in placed.values() if x < ex + width and ex < x + w]
        lines = [h for other, points in paths.items() if other != key for i in range(9)
                 if (h := height_at(points, ex + 10 + i / 8 * (width - 10))) is not None]
        steps = [d for k in range(40) for d in (2 * k, -2 * k)]
        ly = next((ey + d for d in steps if all(abs(ey + d - y) >= gap for y in taken)
                   and all(abs(ey + d - h) >= clear for h in lines)), ey)
        placed[key] = (ly, (ex, width))
    return {key: ly for key, (ly, _) in placed.items()}


def panel(left, top, width, height, title, series, x, y, x_ticks, y_ticks, x_format, y_format, x_title, y_title):
    """series: [(key, [(x, y, solid), ...])]. One plot with recessive grid, 2px lines, points and labels at the ends."""
    ax, ay = Axis(*x[:2], left, left + width, x[2]), Axis(*y[:2], top + height, top, y[2])
    out = [text(left, top - 26, title, 13, INK, weight="600"), text(left, top - 9, y_title, 11)]
    for v in y_ticks:
        out += [line(left, ay.at(v), left + width, ay.at(v)), text(left - 6, ay.at(v) + 4, y_format(v), 11, anchor="end")]
    for v in x_ticks:
        out.append(text(ax.at(v), top + height + 16, x_format(v), 11, anchor="middle"))
    out.append(line(left, top + height, left + width, top + height, "#bdbdbd"))
    out.append(text(left + width / 2, top + height + 34, x_title, 11, anchor="middle"))
    paths = {}
    for key, points in series:
        points = sorted(points)
        d = " ".join(f"{'M' if i == 0 else 'L'}{ax.at(px):.1f},{ay.at(py):.1f}" for i, (px, py, _) in enumerate(points))
        out.append(f'<path d="{d}" fill="none" stroke="{COLORS[key]}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
        for px, py, solid in points:
            out.append(f'<circle cx="{ax.at(px):.1f}" cy="{ay.at(py):.1f}" r="{3.5 if solid else 3}" '
                       f'fill="{COLORS[key] if solid else SURFACE}" stroke="{SURFACE if solid else COLORS[key]}" stroke-width="1.5"/>')
        paths[key] = [(ax.at(px), ay.at(py)) for px, py, _ in points]
    for key, ly in place_labels(paths, NAMES).items():
        ex, ey = paths[key][-1]
        if abs(ly - ey) > 3:
            out.append(line(ex + 5, ey, ex + 12, ly, MUTED))
        out += [f'<circle cx="{ex + 17:.1f}" cy="{ly:.1f}" r="4" fill="{COLORS[key]}"/>', text(ex + 25, ly + 4, NAMES[key], 12, INK)]
    return out


def figure(width, height, parts):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" {FONT}>\n'
            f'<rect width="{width}" height="{height}" fill="{SURFACE}"/>\n' + "\n".join(parts) + "\n</svg>\n")


def sweep(single, prefix, tier, value):
    """[(param, value, solid)] of the tests <prefix>* of a tier."""
    out = []
    for (test, t), c in single.items():
        if t == tier and test.startswith(prefix) and c.value is not None:
            v = value(c)
            if v is not None:
                out.append((c.records[0]["param"], v, c.status == "ok"))
    return out


def latency(single, note):
    series = [(t, sweep(single, "memory.latency.random_", t, lambda c: c.ns)) for t in "SPE"]
    series = [s for s in series if s[1]]
    if not series:
        return None
    ticks = [1 << k for k in range(14, 29, 2)]
    top = 1.2 * max(v for _, points in series for _, v, _ in points)
    return figure(760, 400, panel(60, 60, 560, 280, "Load-to-use latency, random order", series, (1 << 14, 1 << 28, True),
                                  (0.5, top, True), ticks, [v for v in (0.5, 1, 2, 5, 10, 20, 50, 100, 200) if v <= top], bytes_label,
                                  lambda v: f"{v:g}", "footprint in bytes" + note, "ns per load, logarithmic"))


def bandwidth(single, note):
    parts, found = [], False
    for i, (kind, title) in enumerate((("load", "Read"), ("store", "Write"), ("copy", "Copy (read + write)"))):
        series = []
        for t in "SPE":
            points = [(c.records[0]["param"], 1 / c.ns, c.status == "ok") for (test, tier), c in single.items()
                      if tier == t and test.rsplit("_", 1)[0] == f"memory.stream.{kind}" and c.value is not None and c.ns]
            if points:
                series.append((t, points))
        if series:
            found = True
            top = 330 if kind == "copy" else 250
            parts += panel(56 + i * 390, 60, 240, 250, title + ", one core", series, (1 << 14, 1 << 29, True), (0, top, False),
                           [1 << k for k in range(14, 30, 5)], range(0, top + 1, 50), bytes_label, str, "footprint in bytes" + note, "GB/s")
    return figure(1190, 370, parts) if found else None


def scaling(teams, test, title, unit, scale, ticks, note):
    series = []
    for t in "SPEA":
        points = [(n, c.value * scale, c.status == "ok") for (name, tier, n), c in teams.items()
                  if name == test and tier == t and c.value is not None]
        if points:
            series.append((t, points))
    if not series:
        return None
    return figure(760, 400, panel(60, 60, 560, 280, title, series, (0.5, 12.5, False), (0, ticks[-1], False), range(1, 13),
                                  ticks, str, lambda v: f"{v:g}", "threads" + note, unit))


def windows(single):
    series = []
    for t in "SPE":
        points = sweep(single, "incore.window.mixed1_late_", t, lambda c: c.value)
        if points:
            series.append((t, points))
    if not series:
        return None
    top = 100 * math.ceil(max(v for _, p in series for _, v, _ in p) / 100)
    return figure(760, 400, panel(60, 60, 560, 280, "Out-of-order window: two late loads with N ordinary instructions after each",
                                  series, (0, 1600, False), (0, top, False), range(0, 1601, 200), range(0, top + 1, 200), str, str,
                                  "N", "cycles for both; the step shows where N no longer fits"))


def comparison():
    """Predicted against measured rate of every assembly kernel, from model/comparison.json."""
    path = ROOT / "model" / "comparison.json"
    if not path.is_file():
        return None
    with open(path) as f:
        rows = json.load(f)["kernels"]
    size, left, top = 420, 70, 60
    ax, ay = Axis(0.05, 600, left, left + size, True), Axis(0.05, 600, top + size, top, True)
    out = [text(left, top - 26, "Kernels: predicted against measured", 13, INK, weight="600"),
           text(left, top - 9, "predicted operations per cycle, logarithmic", 11)]
    for v in (0.1, 1, 10, 100):
        out += [line(left, ay.at(v), left + size, ay.at(v)), line(ax.at(v), top, ax.at(v), top + size),
                text(left - 6, ay.at(v) + 4, f"{v:g}", 11, anchor="end"), text(ax.at(v), top + size + 16, f"{v:g}", 11, anchor="middle")]
    out.append(line(ax.at(0.05), ay.at(0.05), ax.at(600), ay.at(600), MUTED, 1.5, "6 4"))
    out.append(text(left + size / 2, top + size + 34, "measured operations per cycle, logarithmic", 11, anchor="middle"))
    for r in rows:
        out.append(f'<circle cx="{ax.at(r["measured"]):.1f}" cy="{ay.at(r["predicted"]):.1f}" r="4.5" fill="{COLORS[r["tier"]]}" '
                   f'stroke="{SURFACE}" stroke-width="1.5"/>')
    for i, t in enumerate("SPE"):
        mine = [abs(r["predicted"] / r["measured"] - 1) for r in rows if r["tier"] == t]
        if mine:
            y = top + 20 + 40 * i
            out += [f'<circle cx="{left + size + 26}" cy="{y}" r="4.5" fill="{COLORS[t]}"/>', text(left + size + 36, y + 4, NAMES[t], 12, INK),
                    text(left + size + 36, y + 19, f"{sum(e <= 0.1 for e in mine)} of {len(mine)} within 10%", 11)]
    return figure(680, 540, out)


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    out_dir = pathlib.Path(sys.argv[1])
    out_dir.mkdir(parents=True, exist_ok=True)
    runs, single, teams = load(sys.argv[2:])
    # The clock of the Efficiency cores, and with it every time and bandwidth, depends on how the test got there.
    mode_of = {r["run_id"]: r["e_mode"] for r in runs if r["tier"] == "E"}

    def note(results, prefix):
        modes = sorted({mode_of[r["run_id"]] for key, c in results.items() if key[0].startswith(prefix) and key[1] == "E" for r in c.records})
        return f" (Efficiency cores: {' and '.join(modes)} mode)" if modes else ""

    read, outer = "memory.stream.load_128m", "incore.sme.fmopa_d_ch_8"
    figures = {
        "latency": latency(single, note(single, "memory.latency.random_")),
        "bandwidth": bandwidth(single, note(single, "memory.stream.")), "window": windows(single), "model": comparison(),
        "scaling-memory": scaling(teams, read, "Reading memory with several threads", "GB/s", 1, range(0, 201, 50), note(teams, read)),
        "scaling-sme": scaling(teams, outer, "Double-precision outer products with several threads", "GFLOP/s", 128,
                               range(0, 801, 200), note(teams, outer)),
    }
    for name, svg in figures.items():
        if svg:
            (out_dir / f"{name}.svg").write_text(svg)
            print(f"{out_dir / name}.svg")


if __name__ == "__main__":
    main()
