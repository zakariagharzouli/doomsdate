"""How fast a value moves on the whole, however unevenly it does.

``delta.days * 86400 + delta.seconds`` goes up and down in the eyes of someone
who looks at its parts, yet it never strays from the time elapsed by more than
two days.  Such a frame is enough to know that a threshold a year away will not
be crossed next month, without looking at each day in between.

``pace(x)`` is ``(slope, spread, until)``: for every shift ``s < until``, the
position of the value (see :func:`nodes.num`) lies within ``spread`` of
``slope * s + constant``.  ``None`` when nothing is known.  With ``here``, the
frame is the one that starts there: narrower, but it may not last.
"""

from __future__ import annotations

import math
import operator
from typing import Any

from .nodes import (
    DAY, FAR, HOUR, LIN, MINUTE, SECOND, STEP, Clock, Node, TzSource, TzWallSource, num, rdate, rdatetime, rdelta,
)

_FLOORS = (int, math.floor)
_UNITS = {".seconds": SECOND, ".second": SECOND, ".minute": MINUTE, ".hour": HOUR}


def axis(v: Any) -> str:
    """The numeric axis on which :func:`num` puts a value."""
    if isinstance(v, (rdatetime, rdelta)):
        return "µs"
    if isinstance(v, rdate):
        return "days"
    return "number" if isinstance(v, (int, float)) and not isinstance(v, bool) else ""


def pace(x: Any, here: int | None = None, seen: dict | None = None) -> Any:
    if not isinstance(x, Node):
        return (0.0, 0.0, FAR) if axis(x) else None
    if seen is None:
        seen = {}
    if id(x) not in seen:
        try:
            seen[id(x)] = _pace(x, here, seen)
        except Exception:  # noqa: BLE001 - only an accelerator
            seen[id(x)] = None
    return seen[id(x)]


def _scaled(p: Any, k: float, more: float = 0) -> Any:
    return None if p is None else (p[0] * k, p[1] * abs(k) + more, p[2])


def _pace(x: Node, here: int | None, seen: dict) -> Any:
    if isinstance(x, Clock):
        return 1.0, 0.0, FAR
    if here is not None:
        if x.grain >= (DAY if x.kind == STEP else MINUTE) and (x.kind == STEP or x.slope is not None):
            return float(x.slope or 0) if x.kind == LIN else 0.0, 0.0, x.after(here)
        if x.op in _UNITS and x.mono and x.mono[0] == 1 and len(x.args) == 1:  # climbs until its next reset
            p = _scaled(pace(x.args[0], here, seen), 1 / _UNITS[x.op], 1)
            return p and (p[0], p[1], min((p[2], *(q.after(here) for q in x.mono[1]))))
    if x.bounds:
        return 0.0, (x.bounds[1] - x.bounds[0]) / 2, FAR
    if x.kind == LIN and x.slope is not None and x.f is not operator.mod and all(
            isinstance(q, (TzSource, TzWallSource)) for q in x.src):  # an offset is less than a day
        return float(x.slope), DAY * abs(x.slope) * len(x.src), FAR
    v, a = x.ev(0), x.args[0]
    va = a.ev(0) if isinstance(a, Node) else a
    to, frm = axis(v), axis(va)
    if not to or not frm:
        return None
    rounded = 1 if to == "µs" else 0  # durations are whole numbers of microseconds
    if len(x.args) == 1 and isinstance(a, Node):
        p = pace(a, here, seen)
        if x.f in (int, round, math.floor, math.ceil, math.trunc) and to == frm:
            return _scaled(p, 1, 1)
        if x.f is float and to == frm:
            return p
        if x.op == ".days" and isinstance(va, rdelta) or x.op in (".date()", ".toordinal()") and frm == "µs":
            return _scaled(p, 1 / DAY, 1)
        if x.op == ".total_seconds()":
            return _scaled(p, 1e-6)
        return None
    if len(x.args) != 2:
        return None
    b = x.args[1]
    vb = b.ev(0) if isinstance(b, Node) else b
    if x.f in (operator.add, operator.sub):
        p, q = pace(a, here, seen), pace(b, here, seen)
        if p is None or q is None:
            return None
        if x.f is operator.sub:
            q = _scaled(q, -1)
        if to == frm == axis(vb):
            more = 0
        elif frm == axis(vb) == "days" and to == "µs":  # the difference of two dates
            p, q, more = _scaled(p, DAY), _scaled(q, DAY), 0
        elif frm == to == "days" and isinstance(vb, rdelta):
            q, more = _scaled(q, 1 / DAY), 1
        else:
            return None
        return p[0] + q[0], p[1] + q[1] + more, min(p[2], q[2])
    if isinstance(a, Node) == isinstance(b, Node):
        return None
    if x.f is operator.mul:
        return _scaled(pace(a, here, seen), num(vb), rounded) if isinstance(a, Node) else \
            _scaled(pace(b, here, seen), num(va), rounded)
    if isinstance(b, Node) or not num(vb):
        return None
    if x.f is operator.mod:
        return 0.0, abs(num(vb)) / 2, FAR
    if x.f in (operator.truediv, operator.floordiv):
        return _scaled(pace(a, here, seen), 1 / num(vb), 1 if x.f is operator.floordiv else rounded)
    return None


def peel(op: str, a: Any, b: Any) -> tuple[Any, Any]:
    """``int(y) > 1`` is ``y >= 2``: compare what was rounded, which moves evenly.

    The order of the two values returned changes where the outcome does, give
    or take the rounding of the floats.
    """
    while isinstance(a, Node) and isinstance(b, int) and not isinstance(b, bool):
        c = b + (op in (">", "<="))  # a >= c is what matters, or its contrary
        inner = a.args[0]
        if not isinstance(inner, Node):
            break
        v = inner.ev(0)
        if a.f in _FLOORS and len(a.args) == 1 and axis(v) == "number" and (a.f is math.floor or c >= 1):
            a, b = inner, c
        elif a.f is operator.floordiv and axis(v) == "number" and type(a.args[1]) is int and a.args[1] > 0:
            a, b = inner, c * a.args[1]
        elif a.op == ".days" and isinstance(v, rdelta):
            return inner, rdelta(days=c)
        else:
            break
        op = ">="
    return a, b


def frame(a: Any, b: Any, here: int | None = None) -> Any:
    """The frame of ``a - b``, twice as wide since its middle is not known."""
    va, vb = (x.ev(here or 0) if isinstance(x, Node) else x for x in (a, b))
    if not axis(va) or axis(va) != axis(vb) or isinstance(va, rdelta) != isinstance(vb, rdelta):
        return None
    seen: dict = {}
    p, q = pace(a, here, seen), pace(b, here, seen)
    if p is None or q is None:
        return None
    return p[0] - q[0], 2 * (p[1] + q[1]), min(p[2], q[2])


def quiet(a: Any, b: Any, f: tuple, s: int, limit: int) -> int:
    """Up to which shift the order of ``a`` and ``b`` is certainly the one they have at ``s``."""
    va, vb = (num(x.ev(s) if isinstance(x, Node) else x) for x in (a, b))
    slope, spread, until = f
    gap, limit = va - vb, min(limit, until)
    if gap < 0:
        gap, slope = -gap, -slope
    gap -= spread + 1e-9 * (abs(va) + abs(vb)) + 1e-6  # the floats round
    if gap <= 0:
        return s
    if slope >= 0:
        return limit
    return max(s, min(limit, s + int(min(gap / -slope, 1e18))))
