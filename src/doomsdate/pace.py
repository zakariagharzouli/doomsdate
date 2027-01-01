"""How fast a value moves on the whole, however unevenly it does.

``delta.days * 86400 + delta.seconds`` goes up and down in the eyes of someone
who looks at its parts, yet it never strays from the time elapsed by more than
two days.  Such a frame is enough to know that a threshold a year away will not
be crossed next month, without looking at each day in between.

``pace(x)`` is a :class:`Frame`: for every shift ``s`` in ``[since, until)``,
the position of the value (see :func:`nodes.num`) lies within ``spread`` of
``slope * s + constant``.  ``mid`` tells this constant, when it is known, by the
middle of the frame at the shift ``base``.  ``None`` when nothing is known.
With ``here``, the frame is the one that starts there: narrower, but it may not
last.
"""

from __future__ import annotations

import math
import operator
from typing import Any, NamedTuple

from .nodes import (
    DAY, EPOCH, FAR, HOUR, LIN, MINUTE, SECOND, STEP, Clock, Node, TzSource, TzTransitions, TzWallSource, num, rdate,
    rdatetime, rdelta, tz_fixed,
)

_FLOORS = (int, math.floor)
_UNITS = {".seconds": SECOND, ".second": SECOND, ".minute": MINUTE, ".hour": HOUR}
_FIRST_DAY = EPOCH.toordinal()


class Frame(NamedTuple):
    slope: float
    spread: float
    until: int = FAR
    mid: float | None = None
    since: float = -FAR

    def scaled(self, k: float, more: float = 0, shift: float = 0) -> "Frame":
        """``k * x + shift``, give or take ``more``."""
        mid = self.mid
        if mid is not None:
            mid = mid * k
            more += _slack(mid)
            mid += shift
        return Frame(self.slope * k, self.spread * abs(k) + more, self.until, mid, self.since)

    def rounded(self, f: Any, base: int) -> "Frame":
        """What is left by ``int``, ``floor``… moves by steps of one."""
        if f is not int and f is not math.trunc:
            return self.scaled(1, 0.5, {math.floor: -0.5, math.ceil: 0.5}.get(f, 0))
        if self.mid is None or self.mid <= self.spread:
            return self.scaled(1, 1)
        least, until, since = self.mid - self.spread, self.until, self.since
        if self.slope > 0:  # above zero, like floor()
            since = max(since, base - least / self.slope * 0.999)
        elif self.slope < 0:
            until = int(min(until, base - least / self.slope * 0.999))
        return self.scaled(1, 0.5, -0.5)._replace(until=until, since=since)

    def steady(self, v: Any, base: int) -> "Frame | None":
        """For an instant seen from ``v.tzinfo``: as long as the clocks do not change there.

        Dates of the same zone are compared, subtracted and moved by what their
        clocks show, and an hour comes twice in autumn.
        """
        if not isinstance(v, rdatetime) or tz_fixed(v.tzinfo):
            return self
        if self.mid is None or self.slope < 0:
            return None
        zone = TzTransitions.of(v.tzinfo)
        turn, high = zone.after(num(v)), self.mid + self.spread
        if zone.after(math.floor(self.mid - self.spread)) != turn or high >= turn:
            return None
        until = base + int((turn - high) / self.slope) if self.slope else FAR
        return self._replace(until=min(self.until, until), since=max(self.since, base))

    def size(self) -> "Frame | None":
        """``abs(x)``, for what does not go away."""
        if self.slope:
            return None
        if self.mid is None:
            return self
        a, b = self.mid - self.spread, self.mid + self.spread
        low, high = (0.0 if a < 0 < b else min(abs(a), abs(b))), max(abs(a), abs(b))
        return self._replace(mid=(low + high) / 2, spread=(high - low) / 2)


def _slack(*mids: Any) -> float:
    """Floats round, whole numbers (of microseconds) do not."""
    return sum([1e-14 * abs(m) for m in mids if type(m) is not int])


def axis(v: Any) -> str:
    """The numeric axis on which :func:`num` puts a value."""
    if isinstance(v, (rdatetime, rdelta)):
        return "µs"
    if isinstance(v, rdate):
        return "days"
    return "number" if isinstance(v, (int, float)) and not isinstance(v, bool) else ""


def pace(x: Any, here: int | None = None, seen: dict | None = None) -> Frame | None:
    if not isinstance(x, Node):
        return Frame(0.0, 0.0, mid=num(x)) if axis(x) else None
    if seen is None:
        seen = {}
    if id(x) not in seen:
        try:
            seen[id(x)] = _pace(x, here, seen)
        except Exception:  # noqa: BLE001 - only an accelerator
            seen[id(x)] = None
    return seen[id(x)]


def _sum(p: Frame, q: Frame, more: float = 0) -> Frame:
    mid = None
    if p.mid is not None and q.mid is not None:
        mid, more = p.mid + q.mid, more + _slack(p.mid, q.mid)
    return Frame(p.slope + q.slope, p.spread + q.spread + more, min(p.until, q.until), mid, max(p.since, q.since))


def _pace(x: Node, here: int | None, seen: dict) -> Frame | None:
    base = here or 0
    if isinstance(x, Clock):
        return Frame(1.0, 0.0, mid=x.ev(base))
    if here is not None:
        if x.grain >= (DAY if x.kind == STEP else MINUTE) and (x.kind == STEP or x.slope is not None):
            v = x.ev(here)
            mid = num(v) if axis(v) else None
            return Frame(float(x.slope or 0) if x.kind == LIN else 0.0, _slack(mid or 0), x.after(here), mid, here)
        if x.op in _UNITS and x.mono and x.mono[0] == 1 and len(x.args) == 1:  # climbs until its next reset
            p = pace(x.args[0], here, seen)
            return p and p.scaled(1 / _UNITS[x.op], 1)._replace(
                until=min((p.until, *(q.after(here) for q in x.mono[1]))), mid=None, since=here)
    if x.bounds:
        return Frame(0.0, (x.bounds[1] - x.bounds[0]) / 2, mid=(x.bounds[0] + x.bounds[1]) / 2)
    if x.kind == LIN and x.slope is not None and x.f is not operator.mod and all(
            isinstance(q, (TzSource, TzWallSource)) for q in x.src):  # an offset is less than a day
        mid = None if x.src else num(x.ev(base))
        return Frame(float(x.slope), DAY * abs(x.slope) * len(x.src) + _slack(mid or 0), mid=mid)
    v, a = x.ev(base), x.args[0]
    va = a.ev(base) if isinstance(a, Node) else a
    to, frm = axis(v), axis(va)
    if not to or not frm:
        return None
    off = 1 if to == "µs" else 0  # durations are whole numbers of microseconds
    if x.cut and isinstance(a, Node):  # now.replace(microsecond=0)
        p = pace(a, here, seen)
        if x.cut > SECOND:  # clocks change on a whole second
            p = p and p.steady(va, base)
        p = p and p.scaled(1, x.cut // 2, -x.cut // 2)
        return p and (p if x.cut <= SECOND else p.steady(v, base))
    if len(x.args) == 1 and isinstance(a, Node):
        p = pace(a, here, seen)
        if p is None:
            return None
        if x.f in (int, round, math.floor, math.ceil, math.trunc) and to == frm:
            return p.rounded(x.f, base)
        if x.f is abs:
            return p.size()
        if x.f is float and to == frm:
            return p.scaled(1)
        if x.op == ".days" and isinstance(va, rdelta):
            return p.scaled(1 / DAY, 0.5, -0.5)
        if x.op in (".date()", ".toordinal()") and frm == "µs":
            if not tz_fixed(va.tzinfo):  # its day is the one of its zone
                return p.scaled(1 / DAY, 1)._replace(mid=None)
            there = num(va.replace(tzinfo=None)) - num(va)
            return p.scaled(1 / DAY, 0.5, there / DAY + _FIRST_DAY - 0.5)
        if x.op in ("fromtimestamp", "utcfromtimestamp") and frm == "number":
            p = p.scaled(1e6, 1)
            if v.tzinfo is not None or x.op[0] == "u":
                return p
            at, turns = round(va * 1e6), TzTransitions.of(None)  # the local time
            if p.mid is None or p.slope <= 0 or turns.offset(at) != num(v) - at:
                return None
            turn = (turns.after(at) - p.mid - p.spread) / p.slope
            return p._replace(mid=p.mid + num(v) - at, until=min(p.until, base + int(turn)), since=max(p.since, base))
        if x.op == ".total_seconds()":
            return p.scaled(1e-6)
        return None
    if len(x.args) != 2:
        return None
    b = x.args[1]
    vb = b.ev(base) if isinstance(b, Node) else b
    if x.f in (operator.add, operator.sub):
        p, q = pace(a, here, seen), pace(b, here, seen)
        p, q = p and p.steady(va, base), q and q.steady(vb, base)
        if p is None or q is None:
            return None
        if x.f is operator.sub:
            q = q.scaled(-1)
        if to == frm == axis(vb):
            p = _sum(p, q)
            return p.steady(v, base) if p.mid is None or num(v) == num(va) + num(vb) * (1 if x.f is operator.add else -1) \
                or to == "number" else None
        if frm == axis(vb) == "days" and to == "µs":  # the difference of two dates
            return _sum(p.scaled(DAY), q.scaled(DAY))
        if frm == to == "days" and isinstance(vb, rdelta):
            return _sum(p, q.scaled(1 / DAY), 1)
        return None
    if isinstance(a, Node) == isinstance(b, Node):
        return None
    if x.f is operator.mul:
        p, k = (pace(a, here, seen), num(vb)) if isinstance(a, Node) else (pace(b, here, seen), num(va))
        return p and p.scaled(k, off)
    if isinstance(b, Node) or not num(vb):
        return None
    if x.f is operator.mod:
        return Frame(0.0, abs(num(vb)) / 2, mid=num(vb) / 2)
    if x.f in (operator.truediv, operator.floordiv):
        p = pace(a, here, seen)
        return p and (p.scaled(1 / num(vb), 0.5, -0.5) if x.f is operator.floordiv else p.scaled(1 / num(vb), off))
    return None


def peel(op: str, a: Any, b: Any) -> tuple[Any, Any, str]:
    """``int(y) > 1`` is ``y >= 2``: compare what was rounded, which moves evenly.

    The order of the two values returned changes where the outcome does, give
    or take the rounding of the floats.  The third says which order it is.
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
            return inner, rdelta(days=c), ">="
        else:
            break
        op = ">="
    return a, b, op


def lean(op: str, a: Any, b: Any) -> float:
    """Between whole numbers, ``a <= b`` is ``a < b + 0.5``."""
    if any([type(x.ev(0) if isinstance(x, Node) else x) is not int for x in (a, b)]):
        return 0
    return {"<=": -0.5, ">": -0.5, "<": 0.5, ">=": 0.5}.get(op, 0)


def frame(a: Any, b: Any, here: int | None = None) -> Frame | None:
    """The frame of ``a - b``."""
    va, vb = (x.ev(here or 0) if isinstance(x, Node) else x for x in (a, b))
    if not axis(va) or axis(va) != axis(vb) or isinstance(va, rdelta) != isinstance(vb, rdelta):
        return None
    seen: dict = {}
    p, q, base = pace(a, here, seen), pace(b, here, seen), here or 0
    if isinstance(va, rdatetime) and va.tzinfo is vb.tzinfo:
        p, q = p and p.steady(va, base), q and q.steady(vb, base)
    return None if p is None or q is None else _sum(p, q.scaled(-1))


def quiet(a: Any, b: Any, more: float, f: Frame, s: int, limit: int, base: int = 0) -> int:
    """Up to which shift the order of ``a + more`` and ``b`` is certainly the one they have at ``s``."""
    if s < f.since:
        return s
    limit = min(limit, f.until)
    va, vb = (num(x.ev(s) if isinstance(x, Node) else x) for x in (a, b))
    gap, rounding = va - vb + more, 1e-9 * (abs(va) + abs(vb)) + 1e-6
    far = _far(gap, f.slope, 2 * f.spread + rounding, s, limit)  # twice: where the frame is is not known
    if far < limit and f.mid is not None:
        mid = f.mid + more + f.slope * (s - base)
        if (mid > 0) == (gap > 0):
            far = max(far, _far(mid, f.slope, f.spread + 1e-14 * abs(mid) + 1e-9, s, limit))
    return far


def _far(gap: float, slope: float, spread: float, s: int, limit: int) -> int:
    if gap < 0:
        gap, slope = -gap, -slope
    gap -= spread
    if gap <= 0:
        return s
    if slope >= 0:
        return limit
    return max(s, min(limit, s + int(min(gap / -slope, 1e18))))
