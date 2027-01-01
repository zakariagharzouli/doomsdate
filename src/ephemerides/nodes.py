"""Values as functions of the launch instant.

A program run reads the clock.  If the same run had been launched ``s``
microseconds later, each reading would have returned a value ``s``
microseconds larger.  A :class:`Node` is the closed form of one run-time value
as a function of that shift ``s``:

* ``node.ev(s)`` re-executes the *real* Python operation on the shifted
  operands, so the semantics (float rounding, calendar rules, exceptions) are
  those of the interpreter, not of a model;
* ``node.after(s)`` is the next shift at which the function may stop being
  "simple" (constant or affine).  Breaks are always a superset of the true
  ones: being early costs time, never correctness.

Between two breaks a node is either constant (``STEP``) or affine (``LIN``).
Everything else is expressed as a ``STEP`` that may change every microsecond.
"""

from __future__ import annotations

import datetime as _dt
import math
import os
import time as _time
from bisect import bisect_right
from typing import Any, Callable, Sequence

STEP, LIN = 0, 1

SECOND = 1_000_000
MINUTE = 60 * SECOND
HOUR = 60 * MINUTE
DAY = 24 * HOUR
WEEK = 7 * DAY
MONTH = 28 * DAY
YEAR = 365 * DAY

GRAIN = {
    "microsecond": 1, "second": SECOND, "minute": MINUTE, "hour": HOUR,
    "day": DAY, "week": WEEK, "month": MONTH, "year": YEAR,
}

# The genuine C classes, captured before anything is patched.


def _builtin(cls: Any) -> Any:
    """The class made by CPython, even if a test tool is faking the clock."""
    return next(c for c in cls.__mro__ if not c.__flags__ & (1 << 9))  # not a heap type


rdatetime, rdate, rtime, rdelta = map(_builtin, (_dt.datetime, _dt.date, _dt.time, _dt.timedelta))


def __dir__() -> list[str]:
    """Hide the genuine clock objects from tools that patch every module they see."""
    return ["Node"]
rtimezone, rtzinfo = _dt.timezone, _dt.tzinfo
UTC = rtimezone.utc
EPOCH = rdatetime(1970, 1, 1)
EPOCH_UTC = rdatetime(1970, 1, 1, tzinfo=UTC)
TICK = rdelta(microseconds=1)
_localtime = _time.localtime

FAR = 1 << 62  # later than any instant we reason about


class Raised:
    """What a node evaluates to, inside a guard, when the program would raise."""

    __slots__ = ("exc",)

    def __init__(self, exc: BaseException):
        self.exc = exc

    def __repr__(self) -> str:
        return f"raises {type(self.exc).__name__}: {self.exc}"


def num(v: Any) -> Any:
    """Position of a value on a numeric axis on which clock values are affine."""
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, rdatetime):
        return (v - EPOCH) // TICK if v.tzinfo is None else (v - EPOCH_UTC) // TICK
    if isinstance(v, rdelta):
        return v // TICK
    if isinstance(v, rdate):
        return v.toordinal()
    if isinstance(v, rtime):
        return ((v.hour * 60 + v.minute) * 60 + v.second) * SECOND + v.microsecond
    raise TypeError(type(v))


# --------------------------------------------------------------------------
# Break sources
# --------------------------------------------------------------------------


class Source:
    """An increasing sequence of shifts at which something may change."""

    __slots__ = ("grain", "_from", "_next")

    def __init__(self, grain: int):
        self.grain = grain
        self._from = self._next = None

    def after(self, s: int) -> int:
        """Smallest break strictly greater than ``s`` (``FAR`` if none)."""
        lo, nx = self._from, self._next
        if lo is not None and lo <= s < nx:
            return nx
        nx = self._compute(s)
        self._from, self._next = s, nx
        return nx

    def _compute(self, s: int) -> int:
        raise NotImplementedError


class Every(Source):
    """No structure known: the value may change at any microsecond."""

    __slots__ = ()

    def __init__(self) -> None:
        super().__init__(1)

    def after(self, s: int) -> int:
        return s + 1


def _day_monotone(tr: "TzTransitions", start: int, end: int) -> bool:
    """Whether the local *date* never goes back at an offset change."""
    t = tr.after(start)
    while t < end:
        a, b = tr.offset(t - 1), tr.offset(t)
        if b < a and (t + b) // DAY < (t - 1 + a) // DAY:
            return False
        t = tr.after(t)
    return True


class Local:
    """The local time zone, which the program may change with ``time.tzset()``.

    An observation is solved after the fact, in the zone where it was made.
    """

    zone: str | None = os.environ.get("TZ")  # the program's
    active = zone                            # the C library's, now
    read = 0                                 # last clock reading
    used: dict[str | None, int] = {}         # zone → ``read`` at the last conversion made in it
    _token: Any = _time.tzname
    _tzset = getattr(_time, "tzset", lambda: None)

    @classmethod
    def look(cls) -> None:
        """Notice a change: ``tzset`` always makes a new ``time.tzname``."""
        if _time.tzname is not cls._token:
            cls._token = _time.tzname
            cls.zone = cls.active = os.environ.get("TZ")

    @classmethod
    def use(cls, zone: str | None) -> None:
        if zone != cls.active:
            if zone is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = zone
            cls._tzset()
            cls._token, cls.active = _time.tzname, zone


class TzTransitions:
    """UTC-offset changes of a time zone, discovered by probing.

    Works for any ``tzinfo`` implementation, and for the current local time
    when ``tz`` is ``None``.  Offsets are probed weekly, then bisected, so only
    a pair of opposite changes less than a week apart could be missed.
    """

    CHUNK = 5 * 366 * DAY
    PROBE = WEEK
    _cache: dict[Any, "TzTransitions"] = {}

    def __init__(self, tz: Any):
        self.tz = tz
        self.lo = self.hi = None
        self.instants: list[int] = []
        self.fixed = self._declared_fixed(tz) if tz is not None else _time.tzname == ("UTC", "UTC") and not _time.timezone
        self._settled: bool | None = None
        self._monotone: tuple[int, int, bool] | None = None

    @staticmethod
    def _declared_fixed(tz: Any) -> bool:
        """``pytz.utc``, ``ZoneInfo("UTC")``, ``dateutil.tz.tzutc()``…: these libraries give the offset of
        no date in particular only when it never changes.  Other classes make no such promise."""
        if isinstance(tz, rtimezone):
            return True
        if type(tz).__module__.partition(".")[0] not in ("zoneinfo", "pytz", "dateutil", "pendulum", "backports"):
            return False
        try:
            return tz.utcoffset(None) is not None
        except Exception:  # noqa: BLE001
            return False

    @classmethod
    def of(cls, tz: Any) -> "TzTransitions":
        if tz is None:
            Local.look()
            Local.used[Local.active] = Local.read
            key: Any = Local.active
        else:
            key = (type(tz), id(tz))
        found = cls._cache.get(key)
        if found is None:
            found = cls._cache[key] = cls(tz)  # keeps tz alive, so id is stable
        return found

    def state(self, us: int) -> Any:
        try:
            if self.tz is None:
                t = _localtime(us // SECOND)
                return t.tm_gmtoff, t.tm_zone
            d = (EPOCH_UTC + rdelta(microseconds=us)).astimezone(self.tz)
            return d.utcoffset(), d.tzname()
        except Exception as e:  # noqa: BLE001 - a broken tzinfo is a state too
            return type(e)

    def offset(self, us: int) -> int:
        """UTC offset in µs at an absolute instant."""
        if self.tz is None:
            return _localtime(us // SECOND).tm_gmtoff * SECOND
        off = (EPOCH_UTC + rdelta(microseconds=us)).astimezone(self.tz).utcoffset()
        return off // TICK

    def day_monotone(self, us: int) -> bool:
        if self.fixed:
            return True
        m = self._monotone
        if m is None or not m[0] <= us < m[1] - 40 * YEAR:
            lo, hi = us - YEAR, us + 110 * YEAR
            m = self._monotone = (lo, hi, _day_monotone(self, lo, hi))
        return m[2]

    @property
    def settled(self) -> bool:
        """No change at all, neither to come nor in the past: a run may speak of both."""
        if self._settled is None:
            if not self.fixed:
                self._extend(-70 * YEAR)
                self._extend(max(130 * YEAR, Local.read + 60 * YEAR))
            self._settled = self.fixed or not self.instants
        return self._settled

    def _scan(self, lo: int, hi: int) -> list[int]:
        out, a, sa = [], lo, self.state(lo)
        while a < hi:
            b = min(a + self.PROBE, hi)
            sb = self.state(b)
            if sb != sa:
                x, y = a, b
                while y - x > 1:
                    m = (x + y) // 2
                    if self.state(m) == sa:
                        x = m
                    else:
                        y = m
                out.append(y)
            a, sa = b, sb
        return out

    def _extend(self, us: int) -> None:
        if self.lo is None:
            self.lo = us - self.CHUNK
            self.hi = us + self.CHUNK
            self.instants = self._scan(self.lo, self.hi)
        while us >= self.hi:
            nhi = self.hi + self.CHUNK
            self.instants += self._scan(self.hi, nhi)
            self.hi = nhi
        while us < self.lo:
            nlo = self.lo - self.CHUNK
            self.instants = self._scan(nlo, self.lo) + self.instants
            self.lo = nlo

    def after(self, us: int) -> int:
        if self.fixed:
            return FAR
        limit = us + 60 * YEAR  # a zone silent for 60 years is taken as fixed
        probe = us
        while True:
            self._extend(probe)
            i = bisect_right(self.instants, us)
            if i < len(self.instants):
                return self.instants[i]
            probe = self.hi
            if probe > limit:
                return FAR


class TzSource(Source):
    """Offset changes of ``tz`` seen from an absolute-instant node."""

    __slots__ = ("arg", "tr")

    def __init__(self, arg: "Node", tz: Any):
        super().__init__(YEAR // 2)
        self.arg, self.tr = arg, TzTransitions.of(tz)

    def _compute(self, s: int) -> int:
        nxt = self.arg.after(s)
        try:
            us = instant(self.arg.ev(s))
        except Exception:  # noqa: BLE001
            return nxt
        t = self.tr.after(us)
        return nxt if t >= FAR else min(nxt, s + (t - us))


class FoldSource(TzSource):
    """Beginning and end of the repeated hours of ``tz``."""

    __slots__ = ()

    def _compute(self, s: int) -> int:
        nxt = super()._compute(s)
        try:
            us = instant(self.arg.ev(s))
        except Exception:  # noqa: BLE001
            return nxt
        t = self.tr.after(us - 3 * HOUR)
        if t <= us:
            end = t + self.tr.offset(t - 1) - self.tr.offset(t)
            if end > us:
                return min(nxt, s + end - us)
        return nxt


class TzWallSource(Source):
    """Breaks of ``wall.replace(tzinfo=tz)``: the instant it denotes jumps when
    the wall clock crosses an offset change of ``tz``."""

    __slots__ = ("arg", "tr")

    def __init__(self, wall: "Node", tz: Any):
        super().__init__(YEAR // 4)
        self.arg, self.tr = wall, TzTransitions.of(tz)

    def _compute(self, s: int) -> int:
        nxt = self.arg.after(s)
        if self.tr.fixed or self.arg.kind == STEP:
            return nxt
        try:
            w = num(self.arg.ev(s))
        except Exception:  # noqa: BLE001 - e.g. 30 February
            return nxt
        t = self.tr.after(w - 2 * DAY)
        while t < FAR:
            walls = sorted((t + self.tr.offset(t - 1), t + self.tr.offset(t)))
            for x in walls:
                if x > w:
                    return min(nxt, s + (x - w))
            t = self.tr.after(t)
        return nxt


def instant(v: Any) -> int:
    """Absolute µs since the epoch of an instant-like value."""
    if isinstance(v, int):
        return v
    if v.tzinfo is None:
        return round(v.timestamp() * 1e6)
    return (v - EPOCH_UTC) // TICK


def _next_calendar(v: rdatetime, unit: str) -> rdatetime:
    if unit == "year":
        return rdatetime(v.year + 1, 1, 1)
    if unit == "month":
        return rdatetime(v.year + (v.month == 12), v.month % 12 + 1, 1)
    if unit == "week":
        return rdatetime(v.year, v.month, v.day) + rdelta(days=7 - v.weekday())
    if unit == "day":
        return rdatetime(v.year, v.month, v.day) + rdelta(days=1)
    if unit == "hour":
        return v.replace(minute=0, second=0, microsecond=0) + rdelta(hours=1)
    if unit == "minute":
        return v.replace(second=0, microsecond=0) + rdelta(minutes=1)
    return v.replace(microsecond=0) + rdelta(seconds=1)


def _floor_calendar(v: rdatetime, unit: str) -> rdatetime:
    if unit == "year":
        return rdatetime(v.year, 1, 1)
    if unit == "month":
        return rdatetime(v.year, v.month, 1)
    if unit == "week":
        return rdatetime(v.year, v.month, v.day) - rdelta(days=v.weekday())
    if unit == "day":
        return rdatetime(v.year, v.month, v.day)
    if unit == "hour":
        return v.replace(minute=0, second=0, microsecond=0)
    if unit == "minute":
        return v.replace(second=0, microsecond=0)
    return v.replace(microsecond=0)


def _calendar_key(v: Any, unit: str) -> int:
    """Number of the year, month, … that a date or datetime belongs to."""
    if unit == "year":
        return v.year
    if unit == "month":
        return v.year * 12 + v.month
    days = v.toordinal()
    if unit == "week":
        return (days - 1) // 7
    if unit == "day" or not isinstance(v, rdatetime):
        return days
    if unit == "hour":
        return days * 24 + v.hour
    if unit == "minute":
        return days * 1440 + v.hour * 60 + v.minute
    return days * 86400 + v.hour * 3600 + v.minute * 60 + v.second


class CalendarSource(Source):
    """Shifts at which a *wall-clock* node enters a new year/month/…/second."""

    __slots__ = ("arg", "unit")

    def __init__(self, arg: "Node", unit: str):
        super().__init__(GRAIN[unit] if arg.kind == STEP or arg.slope else 1)
        self.arg, self.unit = arg, unit

    def _compute(self, s: int) -> int:
        if self.arg.kind == STEP:
            mono = self.arg.mono
            if mono is None or not mono[0]:
                return self.arg.after(s)
            try:
                return self._leap(s, mono)
            except Exception:  # noqa: BLE001
                return self.arg.after(s)
        nxt = self.arg.after(s)
        k = self.arg.slope
        if not k:
            return min(nxt, s + 1)
        try:
            v = self.arg.ev(s)
            if k > 0:
                d = (_next_calendar(v, self.unit) - v) // TICK
                step = d if k == 1 else math.ceil(d / k)
            else:
                step = int(((v - _floor_calendar(v, self.unit)) // TICK) / -k) + 1
            return min(nxt, s + step)
        except Exception:  # noqa: BLE001 - e.g. year 9999
            return nxt

    def _leap(self, s: int, mono: tuple) -> int:
        v, unit = self.arg.ev(s), self.unit
        # The clock advances at its own pace: guess from the distance to go.
        w = rdatetime(v.year, v.month, v.day, *((v.hour, v.minute, v.second, v.microsecond)
                                                if isinstance(v, rdatetime) else ()))
        gap = _next_calendar(w, unit) - w if mono[0] > 0 else w - _floor_calendar(w, unit) + TICK
        return _leap(self.arg, lambda x: _calendar_key(x, unit), s, gap // TICK)


def _leap(arg: "Node", key: Callable, s: int, guess: int) -> int:
    """Next change of ``key(arg)``, for a staircase that goes one way until a reset.

    ``key`` must preserve the order of values, at least weakly.
    """
    end = FAR
    for q in arg.mono[1]:
        end = min(end, q.after(s))
    here = key(arg.ev(s))

    def moved(t: int) -> bool:
        try:
            return key(arg.ev(t)) != here
        except Exception:  # noqa: BLE001 - outside the range of dates
            return True

    grain = min(arg.grain, DAY)
    lo, x, step = s, s + max(1, guess), grain
    cap = min(end, s + 400 * YEAR)
    while x < cap and not moved(x):
        lo, x, step = x, x + step, step * 2
    hi = min(x, cap - 1)
    if hi <= lo or x >= cap and not moved(hi):
        return cap
    step = grain
    while hi - step > lo:
        if moved(hi - step):
            hi, step = hi - step, step * 2
        else:
            lo = hi - step
            break
    while hi - lo > 1:
        nxt = arg.after(lo)  # constant until then
        if nxt >= hi:
            return hi
        if moved(nxt):
            return nxt
        lo = nxt
        m = (lo + hi) // 2
        if moved(m):
            hi = m
        else:
            lo = m
    return hi


def _until_it_works(arg: "Node", s: int, nxt: int) -> int:
    """``arg`` cannot be computed at ``s`` (31 April, year 10000): the next shift worth a try before ``nxt``."""
    part, inner = None, arg
    while inner is not part:  # down to the operation that fails by itself
        part = inner
        for a in part.args:
            if isinstance(a, Node) and _fails(a, s):
                inner = a
                break
    if part.kind == STEP:  # the same between two breaks
        return nxt
    nxt = min(nxt, s + 400 * YEAR)
    if not part.slope or abs(part.slope) * (nxt - s) > 1_000_000 * DAY:  # could cross all the dates there are
        return min(nxt, s + SECOND)
    if _fails(part, nxt - 1):
        return nxt
    lo, hi = s, nxt - 1
    while hi - lo > 1:
        m = (lo + hi) // 2
        if _fails(part, m):
            lo = m
        else:
            hi = m
    return hi


def _fails(n: "Node", s: int) -> bool:
    try:
        n.ev(s)
        return False
    except Exception:  # noqa: BLE001
        return True


class ChangeSource(Source):
    """Shifts at which a staircase that goes one way takes another value."""

    __slots__ = ("arg",)

    def __init__(self, arg: "Node", grain: int):
        super().__init__(grain)
        self.arg = arg

    def _compute(self, s: int) -> int:
        try:
            return _leap(self.arg, lambda v: v, s, self.grain)
        except Exception:  # noqa: BLE001
            return self.arg.after(s)


class GridSource(Source):
    """Shifts at which ``owner`` (floor, round, …) of an affine node changes.

    ``unit`` is the spacing of the grid on the numeric axis of ``arg``.  The
    crossing is estimated from the slope and then located exactly by evaluating
    ``owner`` itself, which absorbs any floating-point rounding.
    """

    __slots__ = ("arg", "unit", "offset", "owner")

    def __init__(self, arg: "Node", unit: Any, offset: Any = 0):
        slope = abs(arg.slope) if arg.slope else None
        super().__init__(max(1, int(unit / slope)) if slope else SECOND)
        self.arg, self.unit, self.offset = arg, unit, offset
        self.owner: Node | None = None

    def _slope_at(self, s: int, nxt: int) -> Any:
        if self.arg.slope is not None:
            return self.arg.slope
        t = min(nxt - 1, s + 3600 * SECOND)
        if t <= s:
            return 0
        return (num(self.arg.ev(t)) - num(self.arg.ev(s))) / (t - s)

    def _compute(self, s: int) -> int:
        nxt = self.arg.after(s)
        if self.arg.kind == STEP:
            return nxt
        try:
            k = self._slope_at(s, nxt)
            if not k:
                return nxt
            v = num(self.arg.ev(s)) - self.offset
            base = (v // self.unit) * self.unit
            d = (base + self.unit - v) if k > 0 else (v - base)
            est = s + int(d / abs(k))
            if est >= nxt:
                return nxt
            own = self.owner
            ref = own.ev(s)
            # The true change lies next to the estimate; find it exactly.
            lo = max(s, est - 4)
            if own.ev(lo) != ref:  # estimate overshot: fall back to bisection
                a, b = s, lo
                while b - a > 1:
                    m = (a + b) // 2
                    if own.ev(m) == ref:
                        a = m
                    else:
                        b = m
                return b
            for t in range(lo + 1, est + 6):
                if t >= nxt:
                    return nxt
                if own.ev(t) != ref:
                    return t
            return max(s + 1, est + 5)  # grid point crossed without a change
        except Exception:  # noqa: BLE001
            return _until_it_works(self.arg, s, nxt) if _fails(self.arg, s) else min(nxt, s + 1)


class SignSource(Source):
    """Shifts at which a node changes sign: an affine one, or a staircase that goes one way."""

    __slots__ = ("arg",)

    def __init__(self, arg: "Node"):
        super().__init__(FAR)
        self.arg = arg

    def _compute(self, s: int) -> int:
        if self.arg.kind == STEP:
            try:
                return _leap(self.arg, lambda v: math.copysign(1, num(v)), s, self.arg.grain)
            except Exception:  # noqa: BLE001
                return self.arg.after(s)
        nxt = min(self.arg.after(s), s + 400 * YEAR)
        try:
            negative = num(self.arg.ev(s)) < 0
            if (num(self.arg.ev(nxt - 1)) < 0) == negative:
                return self.arg.after(s)
            lo, hi = s, nxt - 1
            while hi - lo > 1:
                m = (lo + hi) // 2
                if (num(self.arg.ev(m)) < 0) == negative:
                    lo = m
                else:
                    hi = m
            return hi
        except Exception:  # noqa: BLE001 - outside the range of dates
            return _until_it_works(self.arg, s, nxt) if _fails(self.arg, s) else min(nxt, s + SECOND)


# --------------------------------------------------------------------------
# Nodes
# --------------------------------------------------------------------------

MAX_DEPTH = 120


class Node:
    __slots__ = (
        "f", "args", "kind", "slope", "src", "mono", "depth", "op", "trace",
        "layout", "period", "reset", "first", "last", "wall", "tail", "bounds", "beat", "still", "cut", "_s", "_v", "__weakref__",
    )

    def __init__(self, f: Callable, args: Sequence[Any], kind: int, src: tuple = (),
                 slope: Any = None, mono: Any = None, op: str = "?",
                 layout: Any = None):
        if kind == LIN and slope == 0:  # e.g. now - other_now: moves only at breaks
            kind = STEP
        self.f, self.args, self.kind, self.src = f, args, kind, src
        self.slope, self.mono, self.op, self.layout = slope, mono, op, layout
        depth, trace, first, last = 0, None, FAR, 0
        period, reset = 0, ()
        for a in args:
            if isinstance(a, Node):
                trace = a.trace
                if a.depth > depth:
                    depth = a.depth
                if a.first < first:
                    first = a.first
                if a.last > last:
                    last = a.last
                if a.period is None:
                    period = None
                elif period is not None:  # the periods used here (minute, hour, day, week) divide one another
                    period = a.period if a.period > period else period
                    reset = merge(reset, a.reset)
        self.depth, self.trace = depth + 1, trace
        self.first, self.last = first, last  # clock readings behind this value
        self.period: int | None = period or None  # the value repeats, between two ``reset``s
        self.reset: tuple = reset if period else ()
        self.bounds: tuple | None = None  # least and greatest value it can take
        self.cut = 0  # its argument, minus less than this: what is lost by ``.replace(microsecond=0)``
        self.still: dict | None = None  # the fields of a date that never move: hour, minute after ``combine``
        self.beat: tuple | None = None  # between these breaks, a day later it is exactly one day more
        self.tail = 0  # a date or duration that never changes modulo this many µs
        self._s = self._v = self.wall = None

    def ev(self, s: int) -> Any:
        if self._s == s:
            return self._v
        v = self.f(*[a.ev(s) if isinstance(a, Node) else a for a in self.args])
        self._s, self._v = s, v
        return v

    def after(self, s: int) -> int:
        best = FAR
        for q in self.src:
            n = q.after(s)
            if n < best:
                best = n
        return best

    @property
    def grain(self) -> int:
        """Typical distance between breaks; ``FAR`` when there are none."""
        g = FAR
        for q in self.src:
            if q.grain < g:
                g = q.grain
        return g

    def pieces(self, length: int) -> float:
        return sum(length / q.grain for q in self.src)

    def __repr__(self) -> str:
        return describe(self)


MANY = 1 << 24


def between(s: int, rank: int) -> int:
    """The "shift" at which the clock reaches ``s`` right before its reading number ``rank``.

    A number of its own, since nodes remember their last value by shift.
    """
    return -(s * MANY + rank)


class Clock(Node):
    """One reading of the wall clock, in µs since the epoch."""

    __slots__ = ("base",)

    #: When set, all readings return the same instant, given by the "shift".
    held = False
    #: Then, the readings in order, when they have to be told apart (see ``between``).
    ranks: dict[int, int] | None = None

    def __init__(self, base: int, trace: Any):
        super().__init__(None, (), LIN, (), 1, UP, "now")
        self.base = self.first = self.last = base
        self.trace, self.depth = trace, 0

    def ev(self, s: int) -> int:
        if Clock.held:
            if s < 0 and Clock.ranks:  # see between()
                s, rank = divmod(-s, MANY)
                return s if Clock.ranks[self.base] >= rank else s - 1
            return s
        return self.base + s


EVERY = Every()


class Unkeyed(Exception):
    """The expression contains something that cannot be compared structurally."""


def structural_key(x: Any, origin: int, table: dict, seen: dict | None = None) -> Any:
    """Equal keys ⇒ the same function of the launch instant.

    Expressions share their parts, so each distinct part gets a number, handed
    out by ``table``, instead of being spelt out wherever it is used.
    """
    if isinstance(x, Clock):
        if Clock.held:
            return ("now", Clock.ranks[x.base] if Clock.ranks else 0)
        return ("now", x.base - origin)
    if not isinstance(x, Node):
        return _constant_key(x)
    if seen is None:
        seen = {}
    k = seen.get(id(x))
    if k is None:
        key = (_function_key(x.f), *[structural_key(a, origin, table, seen) for a in x.args])
        k = seen[id(x)] = ("part", table.setdefault(key, len(table)))
    return k


def _constant_key(x: Any) -> Any:
    if isinstance(x, slice):
        return ("slice", x.start, x.stop, x.step)
    if isinstance(x, rtzinfo):
        return (type(x), id(x))
    if x is None or isinstance(x, (int, float, str, rdatetime, rdate, rtime, rdelta, type)):
        fold = getattr(x, "fold", 0)
        return (type(x), x, fold, getattr(x, "tzinfo", None) and id(x.tzinfo))
    if isinstance(x, tuple):
        return tuple(_constant_key(y) for y in x)
    if type(x) is frozenset:
        return ("frozenset", x)
    if type(x) is dict:  # keyword arguments
        return ("dict", tuple((k, _constant_key(v)) for k, v in x.items()))
    if callable(x):
        return _function_key(x)
    raise Unkeyed


def _function_key(f: Any) -> Any:
    code = getattr(f, "__code__", None)
    if code is None:
        try:
            hash(f)
        except TypeError:
            raise Unkeyed from None
        return f
    cells = tuple(_constant_key(c.cell_contents) for c in f.__closure__ or ())
    return (code, cells, tuple(_constant_key(d) for d in f.__defaults__ or ()))


def union(nodes: Sequence[Any]) -> tuple:
    out: list[Source] = []
    for n in nodes:
        if isinstance(n, Node):
            for q in n.src:
                if q not in out:
                    out.append(q)
    return tuple(out)


def lifted(f: Callable, args: Sequence[Any], op: str, layout: Any = None,
           mono: Any = None) -> Node:
    """A pure function of other values: constant wherever its inputs are."""
    nodes = [a for a in args if isinstance(a, Node)]
    if any(n.kind == LIN for n in nodes):
        return Node(f, args, STEP, (EVERY,), op=op, layout=layout, mono=mono)
    return Node(f, args, STEP, union(nodes), op=op, layout=layout, mono=mono)


def common_period(nodes: Sequence["Node"]) -> tuple[int | None, tuple]:
    best, reset = 0, []
    for n in nodes:
        if n.period is None:
            return None, ()
        best = max(best, n.period)
        reset += [q for q in n.reset if q not in reset]
    return (best or None), tuple(reset)


# Monotony.  ``(d, resets)`` states that between two breaks of ``resets`` the
# value only moves in direction ``d`` (+1, -1, 0 for "does not move", or 2 for
# "one way, but which one depends on the stretch").
# ``now.hour`` is ``(+1, midnights)``; ``now.year`` is ``(+1, ())``.

Mono = "tuple[int, tuple] | None"
FLAT = (0, ())
UP = (1, ())


def neg(m: Any) -> Any:
    return m if m is None or m[0] == 2 else (-m[0], m[1])


def merge(a: tuple, b: tuple) -> tuple:
    return a if not b else b if not a else a + tuple(q for q in b if q not in a)


def add_mono(a: Any, b: Any) -> Any:
    if a is None or b is None or a[0] and b[0] and (a[0] != b[0] or a[0] == 2):
        return None
    return (a[0] or b[0], merge(a[1], b[1]))


def mono_of(a: Any) -> Any:
    """The best known monotony; every node has at least a trivial one."""
    if not isinstance(a, Node):
        return FLAT
    if a.mono is not None:
        return a.mono
    if a.kind == STEP:
        return (0, a.src)
    if a.slope is not None:
        return ((a.slope > 0) - (a.slope < 0), a.src)
    return None


# --------------------------------------------------------------------------
# From one day to the next
# --------------------------------------------------------------------------


def tz_fixed(tz: Any) -> bool:
    return tz is None or TzTransitions.of(tz).fixed


def wall(n: Node, at: int = 0) -> Node:
    """The naive wall-clock reading of a datetime node, whose value can be computed at shift ``at``."""
    if n.wall is None:
        v = n.ev(at)
        if v.tzinfo is None:
            return n
        fixed = tz_fixed(v.tzinfo)
        src = n.src if fixed or n.kind == STEP else (*n.src, TzSource(n, v.tzinfo))
        n.wall = Node(strip_tz, (n,), n.kind, src, n.slope, mono_of(n) if fixed else None, "id")
        n.wall.tail, n.wall.still, n.wall.beat = n.tail, n.still, n.beat
    return n.wall


def strip_tz(d: rdatetime) -> rdatetime:
    return d.replace(tzinfo=None)


def only_tz(src: tuple) -> bool:
    return all(type(q) is TzSource for q in src)


def beat_of(w: Node) -> tuple | None:
    """Breaks between which ``w`` gains exactly one day every day: its hour, its weekday are periodic."""
    if w.kind == LIN:
        return w.src if w.slope == 1 and only_tz(w.src) else None
    return w.beat


def beside(a: Any, b: Any, at: int = 0) -> tuple | None:
    """Breaks between which two dates move together, so that what lies between them is the same every day."""
    if not isinstance(a, Node) or not isinstance(b, Node):
        return None
    try:
        x, y = a.ev(at), b.ev(at)
    except Exception:  # noqa: BLE001 - 30 February
        return None
    if isinstance(x, rdatetime) and isinstance(y, rdatetime):
        if x.tzinfo is not y.tzinfo and not (tz_fixed(x.tzinfo) and tz_fixed(y.tzinfo)):
            return None
        a, b = wall(a, at), wall(b, at)
    elif not isinstance(x, rdate) or not isinstance(y, rdate):
        return None
    p, q = beat_of(a), beat_of(b)
    return None if p is None or q is None else merge(p, q)


# --------------------------------------------------------------------------
# Human-readable description of an expression
# --------------------------------------------------------------------------

_INFIX = {"+", "-", "*", "/", "//", "%", "**", "<", "<=", ">", ">=", "==", "!=", "in"}


def _const(v: Any) -> str:
    if isinstance(v, rdatetime):
        return v.isoformat(" ")
    if isinstance(v, (rdate, rtime, rdelta)):
        return str(v)
    r = repr(v)
    return r if len(r) <= 60 else r[:57] + "…"


def describe(x: Any, depth: int = 0) -> str:
    if not isinstance(x, Node):
        return _const(x)
    if isinstance(x, Clock):
        return "now"
    if depth > 6:
        return "…"
    a = [describe(y, depth + 1) for y in x.args]
    op = x.op
    if op == "id":
        return a[0]
    if op in _INFIX and len(a) == 2:
        s = f"{a[0]} {op} {a[1]}"
        return f"({s})" if depth else s
    if op == "[]":
        i = x.args[1]
        if isinstance(i, slice):
            i = ":".join("" if v is None else str(v) for v in (i.start, i.stop))
        return f"{a[0]}[{i}]"
    if op == "concat":
        return " + ".join(a)
    if op.startswith("."):
        rest = ", ".join(a[1:])
        op = op.removesuffix("()")
        plain_field = len(a) == 1 and op == x.op
        return f"{a[0]}{op}" + ("" if plain_field else f"({rest})")
    return f"{op}({', '.join(a)})"
