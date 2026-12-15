"""Isolated, unapproved Steiner V2 planar geometry. No clinical callers.
Input is four already-associated 2D landmarks in one Euclidean frame.
This helper cannot attest the image, orientation, landmark identity or provenance.
"""
from __future__ import annotations

import math

_KEYS = {"S", "N", "A", "B"}
# Dimensionless numerical ambiguity guard, NOT a clinical angle threshold.
_COLLINEAR_EPS = 1e-12


def _point(value: object) -> tuple[float, float] | None:
    if type(value) not in (list, tuple) or len(value) != 2:
        return None
    if any(type(v) not in (int, float) for v in value):
        return None
    try:
        x, y = map(float, value)
    except (OverflowError, ValueError):
        return None
    return (x, y) if math.isfinite(x) and math.isfinite(y) else None


def _unit(origin, target):
    dx, dy = target[0] - origin[0], target[1] - origin[1]
    length = math.hypot(dx, dy)
    if not math.isfinite(length) or length == 0:
        return None
    return dx / length, dy / length


def _cross(u, v):
    return u[0] * v[1] - u[1] * v[0]


def _angle(u, v, cross):
    return math.degrees(math.atan2(abs(cross), u[0] * v[0] + u[1] * v[1]))


def steiner_angles_triplet_v2(landmarks: object) -> dict[str, float] | None:
    """Atomic raw SNA/SNB/ANB in degrees; never rounds or infers a landmark.
    Reject missing, malformed, degenerate or opposite-half-plane inputs.
    A and B may coincide (ANB=0). A global reflection preserves geometry;
    absolute anatomical orientation and same-image provenance are external gates.
    """
    if type(landmarks) is not dict or set(landmarks) != _KEYS:
        return None
    points = {key: _point(value) for key, value in landmarks.items()}
    if any(p is None for p in points.values()):
        return None
    n = points["N"]
    u, a, b = (_unit(n, points[key]) for key in ("S", "A", "B"))
    if u is None or a is None or b is None:
        return None
    ca, cb = _cross(u, a), _cross(u, b)
    if min(abs(ca), abs(cb)) <= _COLLINEAR_EPS or (ca > 0) != (cb > 0):
        return None
    sna, snb = _angle(u, a, ca), _angle(u, b, cb)
    anb = sna - snb
    if not all(map(math.isfinite, (sna, snb, anb))):
        return None
    return {"SNA": sna, "SNB": snb, "ANB": anb if anb != 0 else 0.0}
