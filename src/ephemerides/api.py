"""Library use: results that know until when they are true."""

from __future__ import annotations

import functools
import threading
import time as _time
import warnings
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterator

from . import clock, rewrite
from .nodes import EPOCH_UTC, EVERY, FAR, LIN, TICK, YEAR, Local, Raised, rdatetime, rdelta
from .spans import Spans
from .solver import Memo
from .trace import PACKAGE_DIR, Folded, Trace, rt, tracing
from .values import TRACKED, _rewrap, pin, plain

_monotonic = _time.monotonic
_time_ns = _time.time_ns  # genuine: this module is imported before any patching


def _now_us() -> int:
    """The time as the program sees it (``freezegun`` and the like included)."""
    return int(plain(_time.time_ns())) // 1000


def _instant(us: int) -> datetime:
    try:
        return EPOCH_UTC + rdelta(microseconds=us)
    except OverflowError:
        return rdatetime.max.replace(tzinfo=timezone.utc)


def _us(t: Any) -> int:
    if isinstance(t, (int, float)):
        return int(t * 1_000_000)
    if t.tzinfo is None:
        raise ValueError("naive datetime: give an aware one (e.g. tzinfo=timezone.utc)")
    return (t - EPOCH_UTC) // TICK


@dataclass(frozen=True)
class Cause:
    """Why a result will stop being valid."""

    expression: str
    file: str
    line: int
    function: str

    def __str__(self) -> str:
        if not self.file:
            return self.expression
        return f"{self.expression}  ({self.file}:{self.line}, in {self.function})"


@dataclass(frozen=True)
class Forecast:
    """A value, and the interval of call instants over which it is unchanged.

    ``valid_until`` is ``None`` when nothing in the computation depends on the
    calendar (within the search limit).  ``exact`` is ``False`` when the solver
    stopped early: the value is then valid *at least* until ``valid_until``.
    ``moving`` is true when the result itself varies continuously with time.
    """

    value: Any
    computed_at: datetime
    valid_until: datetime | None
    exact: bool = True
    moving: bool = False
    cause: Cause | None = None
    exception: BaseException | None = None

    def result(self) -> Any:
        """The value, or raise what the function raised."""
        if self.exception is not None:
            raise self.exception
        return self.value

    @property
    def remaining(self) -> timedelta | None:
        if self.valid_until is None:
            return None
        return self.valid_until - _instant(_time_ns() // 1000)


def _settle(x: Any, tr: Trace, moving: list, depth: int = 0) -> Any:
    """Copy of a result with every tracked leaf observed and made ordinary."""
    t = type(x)
    if t in TRACKED:
        n = x._n
        if n is not None and n.trace is tr and (n.kind == LIN or EVERY in n.src):
            moving.append(n)
            return _rewrap(None, t._plain(x))
        # The class named ``datetime.date`` in this process, whichever it is.
        return _rewrap(None, pin(x, "returned"))
    if depth > 30:
        return x
    if t is list:
        return [_settle(y, tr, moving, depth + 1) for y in x]
    if t is tuple:
        return tuple(_settle(y, tr, moving, depth + 1) for y in x)
    if t is set:
        return {_settle(y, tr, moving, depth + 1) for y in x}
    if t is dict:
        return {_settle(k, tr, moving, depth + 1): _settle(v, tr, moving, depth + 1)
                for k, v in x.items()}
    d = getattr(x, "__dict__", None)
    if type(d) is dict and depth < 6 and any(type(v) in TRACKED or type(v) in (list, dict, tuple)
                                             for v in d.values()):
        for k, v in list(d.items()):
            new = _settle(v, tr, moving, depth + 1)
            if new is not v:
                try:
                    object.__setattr__(x, k, new)
                except (AttributeError, TypeError):
                    pass
    return x


@dataclass
class Execution:
    """One traced call, with everything needed to know where it repeats."""

    value: Any
    exception: BaseException | None
    trace: Trace
    launch: int
    moving: list = field(default_factory=list)
    fault: Exception | None = None  # raised by this package itself

    def region(self, memo: Memo, within: Spans) -> tuple[Spans, bool]:
        """Launch instants, among ``within``, that reproduce this execution."""
        here = self.launch
        if self.trace.incomplete is not None:
            return Spans([(here, here + 1)]), False
        out, exact = within, True
        for g in sorted(self.trace.guards, key=lambda g: -g.grain):  # coarse conditions first
            if isinstance(g, Folded):
                sp, ok = g.truth(memo.lo - here, memo.hi - here)
                sp = sp.shift(here)
            else:
                sp, ok = memo.truth(g, here, out)
            out, exact = out & sp, exact and ok
        Local.use(Local.zone)
        if not exact:
            pair = out.at(here)
            out = Spans([pair or (here, here + 1)])
        return out, exact


def execute(fn: Callable, args: tuple = (), kwargs: dict | None = None, *, at: int | None = None,
            frozen: bool = False, hi: int = 100 * YEAR, lo: int = 0) -> Execution:
    """Run ``fn`` once with a tracked clock, optionally pretending it is ``at``."""
    clock.install()
    rewrite.instrument_function(fn)
    real_now = _time_ns() // 1000
    launch = real_now if at is None else at
    tr = Trace(lo, hi, shift=launch - real_now, frozen=launch if frozen else None)
    if not rt.live:
        Local.used.clear()  # conversions made for earlier calls do not concern this one
    moving: list = []
    value = exc = None
    with tracing(tr):
        try:
            value = _settle(fn(*args, **(kwargs or {})), tr, moving)
        except clock.FrozenClockError:
            raise
        except Exception as e:  # noqa: BLE001 - an exception is a result like another
            exc = e
    ex = Execution(value, exc, tr, launch, moving)
    if exc is not None and _raised_here(exc):
        # Raised by the operation it stands for, or by a bug of ours?  Ask an untouched run.
        tr = Trace(lo, hi, shift=tr.shift, frozen=tr.frozen)
        tr.passive = True
        with tracing(tr):
            try:
                value, again = fn(*args, **(kwargs or {})), None
            except Exception as e:  # noqa: BLE001
                value, again = None, e
        if type(again) is not type(exc):
            ex.value, ex.exception, ex.fault = value, again, exc
            ex.trace.bucket.incomplete = f"ephemerides failed to follow this call: {exc!r}"
            ex.trace.first_read = ex.trace.first_read or launch
    return ex


def _raised_here(exc: BaseException) -> bool:
    tb = exc.__traceback__
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next
    return tb is not None and tb.tb_frame.f_code.co_filename.startswith(PACKAGE_DIR)


def _cause(g: Any) -> Cause:
    if g.cause == "returned":
        return Cause(f"returned value {g.expression()}", "", 0, "")
    f = g.site.frames[0] if g.site and g.site.frames else ("?", 0, "?")
    return Cause(g.expression(), f[0], f[1], f[2])


def until(fn: Callable, *args: Any, _at: datetime | None = None, _limit: timedelta | None = None,
          **kwargs: Any) -> Forecast:
    """Call ``fn`` and compute until when the call would return the same thing.

    >>> until(lambda: datetime.now() > deadline)      # doctest: +SKIP
    Forecast(value=False, valid_until=<deadline>, …)

    ``fn`` is executed for real, once.  Everything it does with the clock is
    followed; the answer holds as long as its *other* inputs do not change.
    """
    limit = (_limit // TICK) if _limit else 100 * YEAR
    if clock.faked():  # freezegun, time-machine: that clock obeys the test, nothing can be foreseen
        now = _instant(_now_us())
        cause = Cause("the clock is faked", "", 0, "")
        try:
            return Forecast(fn(*args, **kwargs), now, now, False, False, cause)
        except Exception as e:  # noqa: BLE001
            return Forecast(None, now, now, False, False, cause, e)
    ex = execute(fn, args, kwargs, at=None if _at is None else _us(_at), hi=limit)
    end, exact, cause = limit, True, None
    if ex.moving or ex.trace.volatile:
        end = 0
        if ex.moving:
            cause = Cause(f"result varies continuously: {ex.moving[0]!r}", "", 0, "")
        else:
            site, what, _ = next(iter(ex.trace.volatile.values()))
            f = site.frames[0] if site.frames else ("?", 0, "?")
            cause = Cause(f"time read at full resolution: {what}", *f)
    else:
        # Coarse guards first: they bound the search for the fine ones.
        for g in sorted(ex.trace.guards, key=lambda g: -g.grain):
            Local.use(g.zone)
            s, ok = g.next_flip(end)
            if s < end:
                end, exact, cause = s, ok, _cause(g)
        Local.use(Local.zone)
        if ex.trace.incomplete:
            end, exact, cause = 0, False, Cause(ex.trace.incomplete, "", 0, "")
    if ex.fault is not None:
        warnings.warn(f"{ex.trace.incomplete}; its result is right, but only for now", RuntimeWarning, stacklevel=2)
    never = end >= limit
    # Instants are those of the first clock reading: what happens before it
    # cannot matter, and boundaries come out as round as they were written.
    start = ex.trace.first_read or ex.launch
    return Forecast(ex.value, _instant(start), None if never else _instant(start + end),
                    exact, bool(ex.moving), cause, ex.exception)


@dataclass(frozen=True)
class Period:
    """A stretch of time over which a function returns ``value``."""

    start: datetime
    end: datetime
    value: Any
    exception: BaseException | None = None
    exact: bool = True
    moving: bool = False

    def __str__(self) -> str:
        v = f"raises {self.exception!r}" if self.exception is not None else repr(self.value)
        return f"[{self.start.isoformat()} → {self.end.isoformat()}) {v}"


@dataclass
class Timeline:
    """Every value a function takes over a stretch of the future."""

    periods: list[Period]
    runs: int
    complete: bool
    start: datetime
    end: datetime

    def __iter__(self) -> Iterator[Period]:
        return iter(self.periods)

    def __len__(self) -> int:
        return len(self.periods)

    def at(self, t: datetime) -> Period | None:
        lo, hi = 0, len(self.periods)
        while lo < hi:
            m = (lo + hi) // 2
            if self.periods[m].end <= t:
                lo = m + 1
            else:
                hi = m
        if lo < len(self.periods) and self.periods[lo].start <= t:
            return self.periods[lo]
        return None


def timeline(fn: Callable, start: datetime, end: datetime, *args: Any, max_runs: int = 10_000,
             **kwargs: Any) -> Timeline:
    """Tabulate ``fn`` over ``[start, end)`` without sampling.

    The function is executed once per *distinct behaviour*; each execution is
    credited to every instant at which it would unfold identically.  Between
    two consecutive periods of the result nothing happens: this is computed,
    not observed.  The clock is held still during each call.
    """
    a, b = _us(start), _us(end)
    left = Spans([(a, b)])
    found: list[tuple[int, int, Execution, bool]] = []
    runs, memo = 0, Memo(a, b)
    while left and runs < max_runs:
        at = left.pairs[0][0]
        ex = execute(fn, args, kwargs, at=at, frozen=True, lo=a - at, hi=b - at)
        runs += 1
        if ex.fault is not None:
            raise RuntimeError(str(ex.trace.incomplete)) from ex.fault
        if ex.trace.volatile:
            first = next(iter(ex.trace.volatile.values()))
            raise ValueError(
                f"the function uses the time at full resolution ({first[1]} at {first[0]}); "
                "it has no piecewise-constant timeline")
        mine, exact = ex.region(memo, left)
        for lo, hi in mine:
            found.append((lo, hi, ex, exact))
        left = left - mine
    found.sort(key=lambda p: p[0])
    out: list[Period] = []
    for lo, hi, ex, exact in found:
        prev = out[-1] if out else None
        if (prev and _us(prev.end) == lo and not ex.moving and not prev.moving
                and type(prev.exception) is type(ex.exception)
                and str(prev.exception) == str(ex.exception) and _same(prev.value, ex.value)):
            out[-1] = Period(prev.start, _instant(hi), prev.value, prev.exception, exact and prev.exact)
        else:
            out.append(Period(_instant(lo), _instant(hi), ex.value, ex.exception, exact, bool(ex.moving)))
    return Timeline(out, runs, not left, start, end)


def _same(a: Any, b: Any) -> bool:
    try:
        # repr as well: (2, True) == (2, 1), and 1 == 1.0
        return type(a) is type(b) and bool(a == b) and repr(a) == repr(b)
    except Exception:  # noqa: BLE001
        return False


def cached(fn: Callable | None = None, *, maxsize: int = 1024) -> Any:
    """Memoise a function of time: an entry lives exactly as long as it is true.

    Meant for functions whose only changing input is the clock (plus their
    arguments).  Results that move continuously are recomputed on every call.
    """
    if fn is None:
        return functools.partial(cached, maxsize=maxsize)
    store: OrderedDict[Any, tuple[int, int, Any]] = OrderedDict()
    lock = threading.Lock()
    stats = {"hits": 0, "misses": 0}

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        key = (args, tuple(sorted(kwargs.items()))) if kwargs else args
        now = _now_us()
        with lock:
            hit = store.get(key)
            if hit is not None and hit[0] <= now < hit[1]:
                stats["hits"] += 1
                store.move_to_end(key)
                return hit[2]
        f = until(fn, *args, **kwargs)
        value = f.result()  # exceptions are never cached
        end = FAR if f.valid_until is None else _us(f.valid_until)
        with lock:
            stats["misses"] += 1
            store[key] = (_us(f.computed_at), end, value)
            store.move_to_end(key)
            while len(store) > maxsize:
                store.popitem(last=False)
        return value

    wrapper.cache_info = lambda: dict(stats, size=len(store))  # type: ignore[attr-defined]
    wrapper.cache_clear = store.clear  # type: ignore[attr-defined]
    return wrapper


_MISSING = object()


def changes(fn: Callable, *args: Any, max_sleep: float = 3600.0, **kwargs: Any) -> Iterator[Forecast]:
    """Yield a forecast now, then again exactly when the result changes.

    Sleeps in between instead of polling.  Long waits are cut in slices so that
    a clock adjustment (NTP, suspend) is noticed.
    """
    previous: Any = _MISSING
    while True:
        f = until(fn, *args, **kwargs)
        state = (f.value, repr(f.exception))
        if previous is _MISSING or not _same(state, previous):
            previous = state
            yield f
        if f.valid_until is None:
            return
        target = _us(f.valid_until)
        while (d := (target - _time_ns() // 1000) / 1e6) > 0:
            clock.real["sleep"](min(d, max_sleep))


__all__ = ["until", "timeline", "cached", "changes", "Forecast", "Timeline", "Period", "Cause", "Raised"]


def __dir__() -> list[str]:
    return list(__all__)  # see nodes.__dir__
