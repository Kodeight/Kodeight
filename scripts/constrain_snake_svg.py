#!/usr/bin/env python3
"""Replace the upstream solver's perimeter route with an in-grid snake loop.

Platane/snk currently routes the snake through a one-cell outside perimeter to
escape blocked contribution cells. That route includes x/y positions outside
the displayed contribution grid. This postprocessor keeps the generated grid,
colors, viewport, and styling, but rebuilds the animated snake keyframes along
a continuous cycle of adjacent contribution cells.
"""
from __future__ import annotations

import argparse
import re
import xml.etree.ElementTree as ET
from pathlib import Path

SVG_NS = "{http://www.w3.org/2000/svg}"


def contribution_grid(svg: str) -> tuple[list[float], list[float], float]:
    root = ET.fromstring(svg)
    cells: list[tuple[float, float]] = []
    for node in root.iter():
        if node.tag.split("}")[-1] != "rect":
            continue
        classes = node.attrib.get("class", "").split()
        if "c" in classes and "x" in node.attrib and "y" in node.attrib:
            cells.append((float(node.attrib["x"]), float(node.attrib["y"])))

    xs = sorted({x for x, _ in cells})
    ys = sorted({y for _, y in cells})
    if len(xs) < 2 or len(ys) < 2:
        raise ValueError("Could not identify contribution-grid cell coordinates")

    x_steps = {round(b - a, 5) for a, b in zip(xs, xs[1:])}
    y_steps = {round(b - a, 5) for a, b in zip(ys, ys[1:])}
    if len(x_steps) != 1 or len(y_steps) != 1 or x_steps != y_steps:
        raise ValueError(f"Contribution cells are not on a uniform square grid: x={x_steps}, y={y_steps}")
    pitch = x_steps.pop()
    return xs, ys, pitch


def hamiltonian_cycle(width: int, height: int) -> tuple[list[tuple[int, int]], int]:
    """Create an adjacent-cell Hamiltonian loop on the largest even-height grid.

    GitHub's contribution grid normally has seven rows (an odd number of
    cells overall), so a closed loop covering every cell is impossible. The
    loop uses six complete rows, all columns, and remains wholly in-grid.
    """
    active_rows = height if height % 2 == 0 else height - 1
    if width < 2 or active_rows < 2:
        raise ValueError(f"Grid is too small for a closed snake route: {width}x{height}")

    route: list[tuple[int, int]] = [(x, 0) for x in range(width)]
    for y in range(1, active_rows - 1):
        columns = range(width - 1, 0, -1) if y % 2 else range(1, width)
        route.extend((x, y) for x in columns)
    route.extend((x, active_rows - 1) for x in range(width - 1, -1, -1))
    route.extend((0, y) for y in range(active_rows - 2, 0, -1))

    expected = width * active_rows
    if len(route) != expected or len(set(route)) != expected:
        raise AssertionError("Constructed snake loop does not cover each active cell exactly once")
    for a, b in zip(route, route[1:] + route[:1]):
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
            raise AssertionError(f"Snake route contains a non-adjacent jump: {a} -> {b}")
    return route, active_rows


def remove_css_block(css: str, start: int) -> str:
    """Remove one balanced CSS rule beginning at ``start``."""
    opening = css.find("{", start)
    if opening < 0:
        raise ValueError("Malformed CSS rule: opening brace not found")
    depth = 0
    for index in range(opening, len(css)):
        if css[index] == "{":
            depth += 1
        elif css[index] == "}":
            depth -= 1
            if depth == 0:
                return css[:start] + css[index + 1 :]
    raise ValueError("Malformed CSS rule: closing brace not found")


def constrain_svg(source: Path, target: Path) -> dict[str, int | float]:
    svg = source.read_text(encoding="utf-8")
    root = ET.fromstring(svg)
    xs, ys, pitch = contribution_grid(svg)
    columns, rows = len(xs), len(ys)
    route, active_rows = hamiltonian_cycle(columns, rows)

    # The upstream SVG centers 12px dots in 16px cells; derive the true cell
    # origin from that grid inset rather than relying on a hard-coded offset.
    dot_size_match = re.search(r"\.c\{[^}]*width:([\d.]+)px;height:([\d.]+)px", svg)
    if not dot_size_match:
        raise ValueError("Unable to derive contribution-dot size from SVG styles")
    dot_width, dot_height = map(float, dot_size_match.groups())
    inset_x = (pitch - dot_width) / 2
    inset_y = (pitch - dot_height) / 2
    if abs(xs[0] - inset_x) > 0.1 or abs(ys[0] - inset_y) > 0.1:
        raise ValueError("Contribution cell inset does not match the SVG cell-size styles")

    parts: list[int] = []
    for node in root.iter():
        if node.tag.split("}")[-1] == "rect":
            match = re.fullmatch(r"s(\d+)", node.attrib.get("class", "").split()[-1] if node.attrib.get("class") else "")
            if match and "s" in node.attrib.get("class", "").split():
                parts.append(int(match.group(1)))
    parts = sorted(set(parts))
    if not parts or parts != list(range(len(parts))):
        raise ValueError(f"Unexpected snake segment classes: {parts}")

    # Generate one closed, uniformly timed cycle for each of the original
    # nested head/body rectangles. Later segments trail the head by one cell.
    length = len(route)
    rules: list[str] = []
    for part in parts:
        name = f"profile-snake-{part}"
        frames = []
        for step in range(length + 1):
            x, y = route[(step - part) % length]
            pct = step * 100 / length
            frames.append(f"{pct:.5f}%{{transform:translate({x * pitch:g}px,{y * pitch:g}px)}}")
        first_x, first_y = route[(-part) % length]
        rules.append(f"@keyframes {name}{{{''.join(frames)}}}")
        rules.append(
            f".s.s{part}{{transform:translate({first_x * pitch:g}px,{first_y * pitch:g}px);"
            f"animation-name:{name}}}"
        )

    style_start = svg.find("<style>")
    style_end = svg.find("</style>", style_start)
    if style_start < 0 or style_end < 0:
        raise ValueError("SVG style block not found")
    if "profile-snake-0" in svg:
        raise ValueError("SVG appears to have already been constrained")

    css = svg[style_start + len("<style>") : style_end]
    # Delete the upstream solver's perimeter-route keyframes and selectors;
    # retaining inactive out-of-grid keyframes would make the SVG misleading
    # and risks a future CSS rule accidentally reactivating the bad route.
    for part in parts:
        for selector in (f"@keyframes s{part}{{", f".s.s{part}{{"):
            start = css.find(selector)
            if start < 0:
                raise ValueError(f"Expected upstream snake CSS rule is missing: {selector}")
            css = remove_css_block(css, start)
    svg = svg[: style_start + len("<style>")] + css + "".join(rules) + svg[style_end:]

    # Verify generated keyframe destinations and segment rectangles against
    # their grid-cell bounds. This checks geometry, not a clipping viewport.
    translations = re.findall(r"transform:translate\(([\d.]+)px,([\d.]+)px\)", "".join(rules))
    max_x, max_y = (columns - 1) * pitch, (active_rows - 1) * pitch
    if any(float(x) < 0 or float(y) < 0 or float(x) > max_x or float(y) > max_y for x, y in translations):
        raise AssertionError("A generated snake keyframe falls outside the in-grid route")

    for node in root.iter():
        if node.tag.split("}")[-1] != "rect":
            continue
        classes = node.attrib.get("class", "").split()
        if "s" in classes:
            x = float(node.attrib["x"])
            y = float(node.attrib["y"])
            w = float(node.attrib["width"])
            h = float(node.attrib["height"])
            if x < 0 or y < 0 or x + w > pitch or y + h > pitch:
                raise AssertionError(f"Snake segment geometry exceeds its cell: {node.attrib}")

    target.write_text(svg, encoding="utf-8")
    return {
        "width_cells": columns,
        "grid_rows": rows,
        "active_rows": active_rows,
        "route_cells": length,
        "segments": len(parts),
        "cell_pitch_px": pitch,
        "min_x_px": 0,
        "max_x_px": max_x,
        "min_y_px": 0,
        "max_y_px": max_y,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("svg", nargs="+", type=Path, help="One or more generated snake SVGs to repair in place")
    args = parser.parse_args()
    for path in args.svg:
        report = constrain_svg(path, path)
        print(f"{path}: in-grid snake route verified: {report}")


if __name__ == "__main__":
    main()
