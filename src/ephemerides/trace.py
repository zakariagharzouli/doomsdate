"""The record of every time-dependent observation made during one execution."""

from __future__ import annotations

import os
import sys
import threading
from contextvars import ContextVar
from time import perf_counter as _perf_counter
from typing import Any

from .nodes import EVERY, LIN, STEP, YEAR, Clock, Local, Node
from .solver import CMP, LT, Guard
from .spans import Spans

#: As it appears in our own code objects, however the package was imported.
PACKAGE_DIR = os.path.dirname((lambda: 0).__code__.co_filename) + os.sep

SITE_CAP = 256        # guards kept individually per program point
FOLD_SECONDS = 2.0    # time spent solving further ones on the fly, in all


class Site:
    """Program point of an observation, with a little calling context."""

    __slots__ = ("frames",)

    def __init__(self, frames: tuple):
        self.frames = frames  # ((filename, line, function), …) innermost first

    @property
    def file(self) -> str:
        return self.frames[0][0] if self.frames else "?"

    @property
    def line(self) -> int:
        return self.frames[0][1] if self.frames else 0

    def __str__(self) -> str:
        return f"{self.file}:{self.line}"

    __repr__ = __str__


def capture_site(depth: int = 8) -> Site:
    f = sys._getframe(1)
    out: list[tuple[str, int, str]] = []
    while f is not None and len(out) < depth:
        code = f.f_code
        if not code.co_filename.startswith(PACKAGE_DIR):
            out.append((code.co_filename, f.f_lineno or 0, code.co_name))
        f = f.f_back
    return Site(tuple(out))


class Bucket:
    """The observations made while one part of a program (a test…) was running."""

    __slots__ = ("guards", "volatile", "per_site", "incomplete", "folding")

    def __init__(self) -> None:
        self.guards: list[Guard] = []
        self.volatile: dict[tuple[str, int], tuple[Site, str, int]] = {}
        self.per_site: dict[tuple, list] = {}
        self.incomplete: str | None = None  # why this record says nothing for sure
        self.folding = 0.0


def _always(op: str, a: Any, b: Any) -> bool:
    """``x.microseconds > 999999``: settled by what the field can hold."""
    if isinstance(a, Node) and a.bounds and isinstance(b, (int, float)):
        lo, hi = a.bounds
    elif isinstance(b, Node) and b.bounds and isinstance(a, (int, float)):
        (lo, hi), b, op = b.bounds, a, {"<": ">", ">": "<", "<=": ">=", ">=": "<="}.get(op, op)
    else:
        return False
    if op in ("<", ">="):
        return hi < b or lo >= b
    if op in (">", "<="):
        return lo > b or hi <= b
    return b < lo or b > hi


class Trace:
    """Collects guards.  ``[lo, hi)`` is the window of launch shifts of interest."""

    def __init__(self, lo: int = 0, hi: int = 100 * YEAR, shift: int = 0,
                 frozen: int | None = None):
        self.lo, self.hi, self.shift, self.frozen = lo, hi, shift, frozen
        self.bucket = Bucket()
        self.first_read: int | None = None
        self.reads = 0
        self.passive = False  # move the clock, follow nothing
        self.closed = False  # the call is over; a thread it started may still run
        self.made: list | None = None  # numbers created, when they must not outlive the trace
        self.strangers: dict[int, str] = {}  # functions running without having been rewritten
        self.marks: dict[int, int] = {}  # the system's count of readings, at each of those followed
        self.count: Any = None
        self.muted = 0  # observations made to word an error message do not count

    guards = property(lambda self: self.bucket.guards)
    volatile = property(lambda self: self.bucket.volatile)
    incomplete = property(lambda self: self.bucket.incomplete)

    # -- clock ---------------------------------------------------------------

    def read(self, us: int) -> Clock:
        if self.first_read is None:
            self.first_read = us
        self.reads += 1
        Local.read = us
        if self.count is not None:
            self.marks[us] = self.count()
        return Clock(us, self)

    # -- observations ----------------------------------------------------------

    def observe(self, op: str, a: Any, b: Any, outcome: Any, cause: str = "") -> None:
        if self.muted or self.bucket.incomplete:
            return
        g = Guard(op, a, b, outcome, None, cause)
        if g.is_duration:
            return
        if op in CMP and _always(op, a, b):
            return
        if op == "pin" and (g.kind == LIN or EVERY in g.src):
            self._volatile(a, cause)
            return
        Local.look()
        if len(Local.used) > (Local.zone in Local.used) and self._abroad(g):  # another zone was used
            self.bucket.incomplete = "the program changes its local time zone midway"
            return
        g.zone = Local.zone
        f = sys._getframe(1)
        while f is not None and f.f_code.co_filename.startswith(PACKAGE_DIR):
            f = f.f_back
        key = (f.f_code, f.f_lineno, op, outcome if outcome.__class__ is bool else None, g.zone) if f else None
        into = self.bucket
        slot = into.per_site.get(key)
        if slot is None:
            slot = into.per_site[key] = [0, None]
        slot[0] += 1
        if slot[0] > SITE_CAP:
            self._fold(into, slot, g)
            return
        g.site = capture_site()
        into.guards.append(g)

    def _abroad(self, g: Guard) -> bool:
        """Whether part of the observed value may come from another local zone."""
        if self.frozen is not None or self.shift:
            return True
        first = min(x.first for x in (g.a, g.b) if isinstance(x, Node))
        return any(at >= first for zone, at in Local.used.items() if zone != Local.zone)

    def _volatile(self, a: Any, cause: str) -> None:
        site = capture_site()
        key = (site.file, site.line)
        volatile = self.bucket.volatile
        seen = volatile.get(key)
        volatile[key] = (site, cause or repr(a), (seen[2] if seen else 0) + 1)

    def _fold(self, into: Bucket, slot: list, g: Guard) -> None:
        """A loop observes time over and over: solve now, keep one summary."""
        begin = _perf_counter()
        summary: Folded | None = slot[1]
        if summary is None:
            g.site = capture_site()
            summary = slot[1] = Folded(g, self.lo, self.hi)
            into.guards.append(summary)
        else:
            summary.add(g)
        into.folding += _perf_counter() - begin
        if into.folding > FOLD_SECONDS:
            into.incomplete = "the clock is observed too many times"


class Folded(Guard):
    """Conjunction of many guards observed at the same program point."""

    __slots__ = ("region", "lo", "hi", "all_exact", "home", "ends")

    def __init__(self, g: Guard, lo: int, hi: int):
        super().__init__(g.op, g.a, g.b, g.outcome, g.site, g.cause)
        self.lo, self.hi = lo, hi
        self.region, self.all_exact = g.truth(lo, hi)
        self.home, self.ends = self.region.at(0) or (0, 0), [g, g]  # who sets each end of the stretch around the run

    def add(self, g: Guard) -> None:
        self.count += 1
        if g.op in LT and len(self.region) == 1 and not g._plan()[2]:
            lo, hi = self.region.pairs[0]
            if g.holds(lo) and g.holds(hi - 1):
                return
        region, exact = g.truth(self.lo, self.hi)
        self.region = self.region & region
        self.all_exact = self.all_exact and exact
        home = self.region.at(0) or (0, 0)
        for side in (0, 1):
            if home[side] != self.home[side]:
                self.ends[side] = g
        self.home = home

    def truth(self, lo: int, hi: int) -> tuple[Spans, bool]:
        exact = self.all_exact and lo >= self.lo and hi <= self.hi
        return self.region & Spans._raw([(lo, hi)]), exact

    def next_flip(self, limit: int) -> tuple[int, bool]:
        pair = self.region.at(0)
        return (min(pair[1], limit) if pair else 0), self.all_exact


class Runtime:
    """Process-wide switches, read on hot paths."""

    __slots__ = ("live", "scan")

    def __init__(self) -> None:
        self.live = 0          # number of traces currently able to create values
        self.scan: Trace | None = None  # trace shared by every thread (scan mode)


rt = Runtime()
_ctx: ContextVar[Trace | None] = ContextVar("ephemerides_trace", default=None)


def current() -> Trace | None:
    return _ctx.get() or rt.scan


def _start(self: threading.Thread) -> None:
    """A thread started by a traced call belongs to it."""
    follow_pools()
    tr = _ctx.get()
    if tr is not None and not tr.closed:
        run = self.run

        def run_in_trace() -> None:
            self.__dict__.pop("run", None)
            _ctx.set(tr)  # in the context of the new thread, not in ours
            run()
        self.run = run_in_trace  # type: ignore[method-assign]
    _real_start(self)


def _work(init: Any, run: Any) -> tuple:
    """Likewise for a piece of work given to a pool, whichever thread does it."""
    def __init__(self: Any, *args: Any, **kwargs: Any) -> None:
        init(self, *args, **kwargs)
        self._ephemerides = _ctx.get()

    def do(self: Any, *args: Any) -> Any:
        token = _ctx.set(self.__dict__.get("_ephemerides", _ctx.get()))
        try:
            return run(self, *args)
        finally:
            _ctx.reset(token)
    return __init__, do


_real_start = threading.Thread.start


def follow_threads() -> None:
    threading.Thread.start = _start  # type: ignore[method-assign]


def follow_pools() -> None:
    """Called before each traced call: the module may have been imported since."""
    item = getattr(sys.modules.get("concurrent.futures.thread"), "_WorkItem", None)
    if item is not None and "_ephemerides" not in item.__dict__:
        item._ephemerides = None
        item.__init__, item.run = _work(item.__init__, item.run)


class tracing:
    """Make ``trace`` the current trace for the calling context."""

    def __init__(self, trace: Trace):
        self.trace = trace

    def __enter__(self) -> Trace:
        self.token = _ctx.set(self.trace)
        rt.live += not self.trace.passive
        return self.trace

    def __exit__(self, *exc: Any) -> None:
        rt.live -= not self.trace.passive
        self.trace.closed = True
        _ctx.reset(self.token)


__all__ = ["Trace", "Bucket", "Site", "rt", "current", "tracing", "Node", "STEP"]


def __dir__() -> list[str]:
    return ["Trace"]  # see nodes.__dir__
