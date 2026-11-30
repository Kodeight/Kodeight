#!/usr/bin/env python3
"""Keep the generated snake in-grid and synchronize dot-eating animations.

The upstream solver sends its snake around an off-grid perimeter. This
postprocessor replaces only the snake path and per-dot timing: it creates a
smooth adjacent-cell loop covering the full contribution grid, and changes
each active contribution square to the SVG's existing empty-cell color when
the head first reaches it. Grid artwork, colors, dimensions, and viewBox stay
untouched.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

CELL_KEYFRAME_RE = re.compile(r"@keyframes c([0-9a-z]+)\{((?:[^{}]|\{[^{}]*\})*)\}")
SEGMENT_RE = re.compile(r"s(\d+)")


def take_css_rule(css: str, selector: str) -> tuple[str, str]:
    """Remove one CSS rule by selector and return (remaining CSS, full rule)."""
    start = css.find(selector)
    if start < 0 or css.find(selector, start + len(selector)) >= 0:
        raise ValueError(f"Expected exactly one CSS rule: {selector}")
    brace = css.find("{", start)
    if brace < 0:
        raise ValueError(f"Malformed CSS rule: {selector}")
    depth = 0
    for pos in range(brace, len(css)):
        if css[pos] == "{":
            depth += 1
        elif css[pos] == "}":
            depth -= 1
            if depth == 0:
                end = pos + 1
                return css[:start] + css[end:], css[start:end]
    raise ValueError(f"Unclosed CSS rule: {selector}")


def make_route(columns: int, rows: int) -> list[tuple[int, int]]:
    """Build a closed adjacent walk that visits every grid cell."""
    route: list[tuple[int, int]] = []
    for row in range(rows):
        xs = range(columns) if row % 2 == 0 else range(columns - 1, -1, -1)
        route.extend((x, row) for x in xs)
    # Return through rows 5..1 in their original traversal direction. This
    # closes the loop at (0, 0), visits every cell, and avoids immediate
    # reversals that would make the four-cell snake overlap itself.
    for row in range(rows - 2, 0, -1):
        xs = range(columns - 1, -1, -1) if row % 2 else range(columns)
        route.extend((x, row) for x in xs)

    for index, (x, y) in enumerate(route):
        nx, ny = route[(index + 1) % len(route)]
        if abs(x - nx) + abs(y - ny) != 1:
            raise ValueError(f"Route is not a closed adjacent-cell walk at {(x, y)} -> {(nx, ny)}")
    if len(set(route)) != columns * rows:
        raise ValueError("Route does not visit every contribution cell")
    # The trailing four positions must not overlap one another at any point
    # in the repeating cycle.
    for index in range(len(route)):
        tail = [route[(index - offset) % len(route)] for offset in range(4)]
        if len(set(tail)) != 4:
            raise ValueError(f"Snake body overlaps itself near route step {index}")
    return route


def validate_grid(svg: str, root: ET.Element) -> tuple[list[ET.Element], list[ET.Element], int, int, float, float, float]:
    rects = [node for node in root.iter() if node.tag.split("}")[-1] == "rect"]
    cells = [node for node in rects if "c" in node.attrib.get("class", "").split()]
    segments = [node for node in rects if "s" in node.attrib.get("class", "").split()]
    if not cells or not segments:
        raise ValueError("SVG is missing contribution cells or snake segments")

    xs = sorted({float(node.attrib["x"]) for node in cells})
    ys = sorted({float(node.attrib["y"]) for node in cells})
    if len(xs) < 2 or len(ys) < 2:
        raise ValueError("Could not determine contribution-grid dimensions")
    dxs = {round(b - a, 5) for a, b in zip(xs, xs[1:])}
    dys = {round(b - a, 5) for a, b in zip(ys, ys[1:])}
    if len(dxs) != 1 or dxs != dys:
        raise ValueError(f"Grid spacing is inconsistent: x={dxs}, y={dys}")
    pitch = float(next(iter(dxs)))
    if abs(pitch - 16.0) > 0.1:
        raise ValueError(f"Unexpected cell pitch: {pitch}")

    columns, rows = len(xs), len(ys)
    for node in cells:
        col = (float(node.attrib["x"]) - xs[0]) / pitch
        row = (float(node.attrib["y"]) - ys[0]) / pitch
        if abs(col - round(col)) > 0.01 or abs(row - round(row)) > 0.01:
            raise ValueError(f"Contribution cell is not aligned to the grid: {node.attrib}")

    style = re.search(r"\.c\{[^}]*?width:([\d.]+)px;height:([\d.]+)px", svg)
    if not style:
        raise ValueError("Could not determine contribution-square size")
    dot_w, dot_h = map(float, style.groups())
    if dot_w > pitch or dot_h > pitch:
        raise ValueError("Contribution squares exceed the cell pitch")

    # Confirm each snake rectangle fits within one pitch-sized cell.
    for node in segments:
        x = float(node.attrib["x"])
        y = float(node.attrib["y"])
        w = float(node.attrib["width"])
        h = float(node.attrib["height"])
        if x < 0 or y < 0 or x + w > pitch or y + h > pitch:
            raise ValueError(f"Snake segment does not fit inside its grid cell: {node.attrib}")

    return cells, segments, columns, rows, pitch, xs[0], ys[0]


def constrain_svg(path: Path) -> dict[str, int | float]:
    svg = path.read_text(encoding="utf-8")
    root = ET.fromstring(svg)
    original_root_attrs = dict(root.attrib)
    cells, segments, columns, rows, pitch, x_origin, y_origin = validate_grid(svg, root)
    route = make_route(columns, rows)

    # The generated grid's first square is inset 2 px within its 16 px cell;
    # route translations are relative to the pitch grid's top-left origin.
    cell_names: dict[str, tuple[int, int]] = {}
    for node in cells:
        classes = node.attrib.get("class", "").split()
        names = [name[1:] for name in classes if re.fullmatch(r"c[0-9a-z]+", name)]
        if not names:
            continue
        if len(names) != 1:
            raise ValueError(f"Unexpected contribution classes: {classes}")
        name = names[0]
        x = (float(node.attrib["x"]) - x_origin) / pitch
        y = (float(node.attrib["y"]) - y_origin) / pitch
        cell_names[name] = (round(x), round(y))

    if not cell_names:
        raise ValueError("No animated contribution squares were found")

    style_start = svg.find("<style>")
    style_end = svg.find("</style>", style_start)
    if style_start < 0 or style_end < 0:
        raise ValueError("SVG style block not found")
    style_open = style_start + len("<style>")
    css = svg[style_open:style_end]

    # Keep each cell's original contribution level, but replace its old timing
    # with a gray transition timed to the first visit on the new head route.
    levels: dict[str, str] = {}
    for name in cell_names:
        css, old_rule = take_css_rule(css, f"@keyframes c{name}{{")
        match = re.search(r"fill:var\(--(c[0-4])\)", old_rule)
        if not match:
            raise ValueError(f"Unable to retain the original color for cell c{name}")
        levels[name] = match.group(1)

    parts: list[int] = []
    for node in segments:
        classes = node.attrib.get("class", "").split()
        matching = [int(m.group(1)) for item in classes if (m := re.fullmatch(r"s(\d+)", item))]
        if len(matching) != 1:
            raise ValueError(f"Unexpected snake-segment classes: {classes}")
        parts.extend(matching)
    parts = sorted(set(parts))
    if not parts or parts != list(range(len(parts))):
        raise ValueError(f"Unexpected snake segment indices: {parts}")
    for part in parts:
        css, _ = take_css_rule(css, f"@keyframes s{part}{{")
        css, _ = take_css_rule(css, f".s.s{part}{{")

    # Preserve the upstream animation cadence per grid cell (about 120 ms)
    # while allowing the longer, fully in-grid closed walk.
    duration_matches = re.findall(r"animation:[^;}]*?\b([\d.]+)ms", css)
    if not duration_matches or len(set(duration_matches)) != 1:
        raise ValueError(f"Unexpected animation durations in SVG: {duration_matches}")
    old_duration = duration_matches[0]
    new_duration = round(len(route) * 120)
    css = css.replace(f"{old_duration}ms", f"{new_duration}ms")

    rules: list[str] = []
    step_pct = 100.0 / len(route)
    fade_pct = step_pct * 0.1
    for name, (col, row) in cell_names.items():
        try:
            hit = route.index((col, row))
        except ValueError as exc:
            raise ValueError(f"Contribution cell c{name} is not on the route") from exc
        start_pct = hit * step_pct
        empty_pct = min(100.0, start_pct + fade_pct)
        rules.append(
            f"@keyframes c{name}{{{start_pct:.6f}%{{fill:var(--{levels[name]})}}"
            f"{empty_pct:.6f}%,100%{{fill:var(--ce)}}}}"
        )

    for part in parts:
        name = f"profile-snake-{part}"
        frames: list[str] = []
        for step in range(len(route) + 1):
            x, y = route[(step - part) % len(route)]
            pct = step * step_pct
            frames.append(f"{pct:.6f}%{{transform:translate({x * pitch:g}px,{y * pitch:g}px)}}")
        first_x, first_y = route[(-part) % len(route)]
        rules.append(f"@keyframes {name}{{{''.join(frames)}}}")
        rules.append(
            f".s.s{part}{{transform:translate({first_x * pitch:g}px,{first_y * pitch:g}px);"
            f"animation-name:{name}}}"
        )

    svg = svg[:style_open] + css + "".join(rules) + svg[style_end:]
    verified = ET.fromstring(svg)
    if dict(verified.attrib) != original_root_attrs:
        raise AssertionError("SVG root dimensions or viewBox changed")

    translations = [
        (float(x), float(y))
        for x, y in re.findall(r"transform:translate\(([\d.]+)px,([\d.]+)px\)", "".join(rules))
    ]
    max_x, max_y = (columns - 1) * pitch, (rows - 1) * pitch
    if not translations or any(x < 0 or y < 0 or x > max_x or y > max_y for x, y in translations):
        raise AssertionError("Generated snake keyframe falls outside the contribution grid")
    if len(re.findall(r"@keyframes c[0-9a-z]+\{", "".join(rules))) != len(cell_names):
        raise AssertionError("Not all animated contribution cells received hit-synchronized gray keyframes")
    if "@keyframes s0{" in svg or "@keyframes s1{" in svg:
        raise AssertionError("An upstream off-grid snake route remains in the SVG")

    path.write_text(svg, encoding="utf-8")
    return {
        "columns": columns,
        "rows": rows,
        "route_cells": len(route),
        "active_dots": len(cell_names),
        "segments": len(parts),
        "cell_pitch_px": pitch,
        "animation_duration_ms": new_duration,
        "min_x_px": 0,
        "max_x_px": max_x,
        "min_y_px": 0,
        "max_y_px": max_y,
    }


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("Usage: constrain_snake_svg.py <svg> [<svg> ...]")
    for arg in sys.argv[1:]:
        path = Path(arg)
        report = constrain_svg(path)
        print(f"{path}: in-grid route and hit-synchronized empty-cell animation verified: {report}")


if __name__ == "__main__":
    main()
