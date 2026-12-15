"""Turn the generated intake SVGs into the app's compact shape asset (#1040).

usage: python -I tools/intake_pictures/to_flutter.py <all.json> mobile/assets/intake/pictures.json

Each picture becomes a list of shapes the app's painter draws on a 240x180
canvas: circles (fill, or a stroked and dashed ring), rounded rectangles, and
straight-line paths (filled polygons or stroked polylines). The SVG class of a
shape or of its group becomes its animation: lift, pulse, tw (twinkle), arc,
arc2 (rings that draw) or wave. Numbers are rounded to one decimal.
"""

from __future__ import annotations

import json
import re
import sys

_TAG = re.compile(r"<(/?)(g|path|rect|circle)\b([^>]*)>")
_ATTR = re.compile(r'([\w-]+)="([^"]*)"')


def _num(value: str) -> float:
    return round(float(value), 1)


def _paint(attrs: dict[str, str]) -> dict:
    shape: dict = {}
    if attrs.get("fill") and attrs["fill"] != "none":
        shape["fill"] = attrs["fill"]
    if attrs.get("stroke"):
        shape["stroke"] = attrs["stroke"]
        shape["sw"] = _num(attrs.get("stroke-width", "1"))
    if attrs.get("stroke-dasharray"):
        shape["dash"] = [_num(part) for part in attrs["stroke-dasharray"].split()]
    delay = re.search(r"animation-delay:\s*([\d.]+)s", attrs.get("style", ""))
    if delay:
        shape["delay"] = float(delay.group(1))
    return shape


_COMMAND = re.compile(r"([MLQZ])([^MLQZ]*)", re.IGNORECASE)
QUAD_STEPS = 6


def _flatten(d: str) -> list[float]:
    """Absolute M/L/Q/Z paths as one flat point list; curves become short lines."""
    points: list[tuple[float, float]] = []
    for command, args in _COMMAND.findall(d):
        if command.islower() and command.upper() != "Z":
            raise ValueError(f"Relative path command in {d[:40]}")
        values = [float(value) for value in re.findall(r"-?[\d.]+", args)]
        if command.upper() in "ML":
            points.extend(zip(values[0::2], values[1::2]))
        elif command.upper() == "Q":
            for index in range(0, len(values), 4):
                (cx, cy, x, y) = values[index:index + 4]
                sx, sy = points[-1]
                for step in range(1, QUAD_STEPS + 1):
                    t = step / QUAD_STEPS
                    points.append((
                        (1 - t) ** 2 * sx + 2 * (1 - t) * t * cx + t * t * x,
                        (1 - t) ** 2 * sy + 2 * (1 - t) * t * cy + t * t * y,
                    ))
    return [round(coord, 1) for point in points for coord in point]


def convert(svg: str) -> list[dict]:
    shapes: list[dict] = []
    groups: list[str | None] = []
    for closing, tag, raw in _TAG.findall(svg):
        attrs = dict(_ATTR.findall(raw))
        if tag == "g":
            if closing:
                groups.pop()
            else:
                groups.append(attrs.get("class"))
            continue
        if closing:
            continue
        shape = _paint(attrs)
        anim = attrs.get("class") or next((cls for cls in reversed(groups) if cls), None)
        if anim:
            shape["anim"] = anim
        if tag == "circle":
            shape.update(t="c", cx=_num(attrs["cx"]), cy=_num(attrs["cy"]), r=_num(attrs["r"]))
        elif tag == "rect":
            shape.update(
                t="r", x=_num(attrs["x"]), y=_num(attrs["y"]),
                w=_num(attrs["width"]), h=_num(attrs["height"]), rx=_num(attrs.get("rx", "0")),
            )
        else:
            d = attrs["d"]
            shape.update(t="p", pts=_flatten(d), closed=d.rstrip().endswith("Z"))
        shapes.append(shape)
    return shapes


def main(source: str, target: str) -> None:
    pictures = json.load(open(source, encoding="utf-8"))
    converted = {key: convert(svg) for key, svg in sorted(pictures.items())}
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(converted, handle, separators=(",", ":"))
    print(len(converted), "pictures")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
