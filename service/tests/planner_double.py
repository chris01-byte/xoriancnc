"""Double des Bahnplaners: So rechnet LinuxCNC 2.9 einen Bogen (``pmCircleInit``).

Die Reihenfolge der Rechenschritte ist dieselbe, denn es geht um die letzte Stelle.
"""

from __future__ import annotations

import math
from typing import NamedTuple

Vector = tuple[float, float, float]


class PlannedArc(NamedTuple):
    """Welchen Winkel er fährt und wo er damit ankommt."""

    angle: float
    end: Vector


def plan_arc(start: Vector, end: Vector, center: Vector, normal: Vector) -> PlannedArc:
    """Rechne einen Bogen von höchstens einer Umdrehung, linksherum um ``normal``."""
    center = _add(_along(_sub(start, center), normal), center)
    normal = _unit(normal)
    reach = _sub(start, center)
    radius = _length(reach)
    across = _cross(normal, reach)
    leave = _sub(end, center)
    flat = _sub(leave, _along(leave, normal))
    spiral, helix = _length(flat) - radius, _sub(leave, flat)
    flat = _times(_unit(flat), radius)

    cosine = _dot(reach, flat) / (radius * radius)
    angle = math.acos(max(-1.0, min(1.0, cosine)))
    if _dot(_cross(reach, flat), normal) < 1e-8:
        angle = 2 * math.pi - angle
    if _length(_sub(_on_plane(end, normal), _on_plane(start, normal))) < 1e-8:
        angle = 2 * math.pi

    tip = _add(_times(reach, math.cos(angle)), _times(across, math.sin(angle)))
    tip = _add(tip, _times(_unit(tip), spiral))
    return PlannedArc(angle, _add(center, _add(tip, helix)))


def _add(a: Vector, b: Vector) -> Vector:
    return a[0] + b[0], a[1] + b[1], a[2] + b[2]


def _sub(a: Vector, b: Vector) -> Vector:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _times(a: Vector, factor: float) -> Vector:
    return a[0] * factor, a[1] * factor, a[2] * factor


def _dot(a: Vector, b: Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vector, b: Vector) -> Vector:
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _length(a: Vector) -> float:
    return math.sqrt(_dot(a, a))


def _unit(a: Vector) -> Vector:
    length = _length(a)
    return a[0] / length, a[1] / length, a[2] / length


def _along(a: Vector, normal: Vector) -> Vector:
    return _times(normal, _dot(a, normal) / _dot(normal, normal))


def _on_plane(a: Vector, normal: Vector) -> Vector:
    return _sub(a, _along(a, normal))
