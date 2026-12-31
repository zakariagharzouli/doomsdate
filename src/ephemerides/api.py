"""Library use: results that know until when they are true."""

from __future__ import annotations

import collections.abc
import dis
import functools
import gc
import inspect
import math
import sys
import threading
import time as _time
import types
import warnings
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterator

from . import clock, rewrite, watch
from .nodes import DAY, EPOCH_UTC, EVERY, FAR, LIN, TICK, YEAR, Local, Raised, rdatetime, rdelta
from .spans import Spans
from .solver import Memo
from .trace import PACKAGE_DIR, Folded, Trace, current, follow_pools, rt, tracing
from .values import ATOMS, MANY, TRACKED, TFloat, TInt, _rewrap, pin, plain, remade

_monotonic = _time.monotonic
_time_ns = _time.time_ns  # genuine: this module is imported before any patching


def _now_us() -> int:
    """The time as the program sees it (``freezegun`` and the like included)."""
    return int(plain(_time.time_ns())) // 1000


def _outer() -> Trace | None:
    """The call being followed, when the followed program itself uses this package."""
    tr = current()
    return None if tr is None or tr.closed else tr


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

    ``valid_until`` is a guarantee, not a prophecy of change: from that instant
    on the function would follow another path, which may lead to the same value.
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


def _settle(x: Any, tr: Trace, moving: list) -> Any:
    """The result, with every tracked leaf observed and made ordinary."""
    seen: dict[int, Any] = {}

    def settle(x: Any) -> Any:
        t = type(x)
        if t in ATOMS:
            return x
        if t in TRACKED:
            n = x._n
            if n is not None and n.trace is tr and (n.kind == LIN or EVERY in n.src):
                moving.append(n)
                return _rewrap(None, t._plain(x))
            return _rewrap(None, pin(x, "returned"))
        if id(x) in seen:
            return seen[id(x)]
        if len(seen) > MANY:
            raise RecursionError
        seen[id(x)] = x
        if isinstance(x, (tuple, frozenset)):
            new = [settle(y) for y in x]
            if any(p is not q for p, q in zip(new, x)):
                seen[id(x)] = x = remade(x, new) if isinstance(x, tuple) else frozenset(new)
        elif isinstance(x, (list, collections.deque)):
            for i, y in enumerate(x):
                if (z := settle(y)) is not y:
                    x[i] = z
        elif isinstance(x, set):
            new = [settle(y) for y in x]
            if any(p is not q for p, q in zip(new, x)):
                set.clear(x)
                set.update(x, new)
        elif isinstance(x, dict):
            items = [(settle(k), settle(v)) for k, v in dict.items(x)]
            if any(k is not p or v is not q for (k, v), (p, q) in zip(items, dict.items(x))):
                dict.clear(x)
                for k, v in items:
                    dict.__setitem__(x, k, v)
        elif isinstance(x, (collections.abc.Iterator, collections.abc.Awaitable, collections.abc.AsyncIterator)):
            tr.bucket.incomplete = "the result is an iterator or a coroutine: what it will do is not known"
        elif not isinstance(x, (type, types.ModuleType)):
            for k, v in _attributes(x):
                if (z := settle(v)) is not v:
                    _set(x, k, z)
        return x

    try:
        return settle(x)
    except RecursionError:
        tr.bucket.incomplete = "the result is too large to be checked"
        return x


def _set(x: Any, name: str, value: Any) -> None:
    try:
        object.__setattr__(x, name, value)
    except (AttributeError, TypeError):
        pass


def _attributes(x: Any) -> list[tuple[str, Any]]:
    out = []
    try:
        d = object.__getattribute__(x, "__dict__")
        if type(d) is dict and not isinstance(x, (type, types.ModuleType)):
            out += d.items()
    except AttributeError:
        pass
    for c in type(x).__mro__:
        names = c.__dict__.get("__slots__", ())
        for name in (names,) if isinstance(names, str) else names:
            f = c.__dict__.get(name)
            if isinstance(f, types.MemberDescriptorType):
                try:
                    out.append((name, f.__get__(x)))
                except AttributeError:
                    pass
    return out


def _release(tr: Trace) -> None:
    """Make ordinary the followed numbers that the program has stored somewhere.

    They are not real ``int``: native code called later, when nobody watches any
    more, would not take them.
    """
    made, tr.made = tr.made, None
    held: list = [x for x in made or () if sys.getrefcount(x) > 3]  # ``made``, ``x``, the argument
    del made
    for _ in range(4):  # a tuple cannot be changed, but what holds it can
        if not held:
            return
        nested = []
        for box in gc.get_referrers(*held):
            if box is held:
                continue
            if isinstance(box, (tuple, frozenset)):
                nested.append(box)
            elif isinstance(box, dict):
                items = [(_usual(k), _usual(v)) for k, v in dict.items(box)]
                if any(k is not p for (k, _), p in zip(items, dict.keys(box))):
                    dict.clear(box)
                for k, v in items:
                    dict.__setitem__(box, k, v)
            elif isinstance(box, (list, collections.deque)):
                for i, v in enumerate(box):
                    box[i] = _usual(v)
            elif isinstance(box, set):
                items = [_usual(v) for v in box]
                set.clear(box)
                set.update(box, items)
            elif isinstance(box, types.CellType):
                box.cell_contents = _usual(box.cell_contents)
            elif not isinstance(box, (types.FrameType, types.GeneratorType)):
                for k, v in _attributes(box):
                    if (new := _usual(v)) is not v:
                        _set(box, k, new)
        held = nested


def _usual(x: Any) -> Any:
    if type(x) is TInt or type(x) is TFloat:
        return x._v
    if isinstance(x, (tuple, frozenset)):
        new = [_usual(y) for y in x]
        if any(p is not q for p, q in zip(new, x)):
            return remade(x, new) if isinstance(x, tuple) else frozenset(new)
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

    def region(self, memo: Memo, within: Spans, deadline: float = math.inf) -> tuple[Spans, bool]:
        """Launch instants, among ``within``, that reproduce this execution."""
        here = self.launch
        if self.trace.incomplete is not None:
            return Spans([(here, here + 1)]), False
        out, exact = within, True
        for g in sorted(self.trace.guards, key=lambda g: -g.grain):  # coarse conditions first
            if _time.monotonic() > deadline:
                Local.use(Local.zone)
                return Spans(), False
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
    _check(fn)
    clock.install()
    follow_pools()
    sourced = rewrite.instrument_function(fn)
    real_now = _time_ns() // 1000
    launch = real_now if at is None else at
    tr = Trace(lo, hi, shift=launch - real_now, frozen=launch if frozen else None)
    if not rt.live:
        Local.used.clear()  # conversions made for earlier calls do not concern this one
    tr.made = []
    moving: list = []
    value = exc = None
    with tracing(tr):
        watch.start()
        try:
            value = _settle(fn(*args, **(kwargs or {})), tr, moving)
        except clock.FrozenClockError:
            raise
        except Exception as e:  # noqa: BLE001 - an exception is a result like another
            exc = e
        finally:
            watch.stop()
    _release(tr)
    ex = Execution(value, exc, tr, launch, moving)
    if not sourced and tr.reads:
        tr.bucket.incomplete = "the source of this function cannot be found, or has changed since it was loaded"
    if exc is not None and _doubtful(exc):
        # Is this the program's doing, or ours?  Ask an untouched run.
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


def _check(fn: Callable) -> None:
    if inspect.iscoroutinefunction(fn) or inspect.isasyncgenfunction(fn):
        raise TypeError(f"{getattr(fn, '__name__', fn)!r} is asynchronous: calling it runs nothing. Follow the "
                        "ordinary function that looks at the time, or lambda: asyncio.run(…)")


_RAISE = {dis.opmap["RAISE_VARARGS"], dis.opmap["RERAISE"]}


def _doubtful(exc: BaseException | None) -> bool:
    """Whether native code, or this package, may have refused a followed value.

    Not so when every exception of the chain comes from a ``raise`` statement of
    the program, except for the types that a wrong operand produces.
    """
    seen = 0
    while exc is not None and seen < 20:
        if isinstance(exc, (TypeError, AttributeError, SystemError)):
            return True
        tb = exc.__traceback__
        while tb is not None and tb.tb_next is not None:
            tb = tb.tb_next
        if tb is None or tb.tb_frame.f_code.co_filename.startswith(PACKAGE_DIR) \
                or tb.tb_frame.f_code.co_code[tb.tb_lasti] not in _RAISE:
            return True
        exc, seen = exc.__cause__ or exc.__context__, seen + 1
    return False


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
    at = None if _at is None else _us(pin(_at))
    outer = _outer()
    if outer is not None:  # the answer tells the time: whoever asked depends on every instant
        at = _now_us() if at is None else at
        outer.bucket.incomplete = "until() was called inside"
    ex = execute(fn, args, kwargs, at=at, frozen=outer is not None and outer.frozen is not None, hi=limit)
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
        # Coarse guards first: they bound the search for the fine ones.  Near
        # instants first too: what never happens is as long to establish as the
        # time considered.
        guards = sorted(ex.trace.guards, key=lambda g: -g.grain)
        horizon = 2 * DAY
        while cause is None:
            for g in guards:
                Local.use(g.zone)
                s, ok = g.next_flip(min(end, horizon))
                if s < min(end, horizon):
                    end, exact, cause = s, ok, _cause(g)
            if horizon >= limit:
                break
            horizon = min(horizon * 16, limit)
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
             max_seconds: float = math.inf, **kwargs: Any) -> Timeline:
    """Tabulate ``fn`` over ``[start, end)`` without sampling.

    The function is executed once per *distinct behaviour*; each execution is
    credited to every instant at which it would unfold identically.  Between
    two consecutive periods of the result nothing happens: this is computed,
    not observed.  The clock is held still during each call.

    ``max_runs`` and ``max_seconds`` bound the work; if either stops it, the
    timeline is right where it speaks but has holes, and ``complete`` is false.
    Functions that reason to the second (countdowns) are slow to tabulate over
    years; :func:`until` answers for one instant at a time.
    """
    start, end = pin(start), pin(end)
    a, b = _us(start), _us(end)
    left = Spans([(a, b)])
    found: list[tuple[int, int, Execution, bool]] = []
    runs, hopeless, memo = 0, 0, Memo(a, b)
    deadline = _time.monotonic() + max_seconds
    while left and runs < max_runs and _time.monotonic() < deadline:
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
        if ex.trace.incomplete:
            hopeless += 1
            if hopeless > 3:  # the first runs find what is to be followed
                raise ValueError(f"the future of this function cannot be told: {ex.trace.incomplete}")
            continue
        hopeless = 0
        mine, exact = ex.region(memo, left, deadline)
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
    Cached functions may call one another.
    """
    if fn is None:
        return functools.partial(cached, maxsize=maxsize)
    _check(fn)
    store: OrderedDict[Any, tuple[int, int, Any]] = OrderedDict()
    lock = threading.Lock()
    stats = {"hits": 0, "misses": 0}

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if _outer() is not None:  # called by a function being followed, which must see the reasons
            rewrite.instrument_function(fn)
            return fn(*args, **kwargs)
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


def changes(fn: Callable, *args: Any, max_sleep: float = 3600.0, poll: float = 1.0,
            **kwargs: Any) -> Iterator[Forecast]:
    """Yield a forecast now, then again exactly when the result changes.

    Sleeps in between instead of polling.  Long waits are cut in slices so that
    a clock adjustment (NTP, suspend) is noticed.  A function that cannot be
    followed is simply called every ``poll`` seconds.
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
        if f.valid_until <= f.computed_at:
            clock.real["sleep"](poll)
        while (d := (target - _time_ns() // 1000) / 1e6) > 0:
            clock.real["sleep"](min(d, max_sleep))


__all__ = ["until", "timeline", "cached", "changes", "Forecast", "Timeline", "Period", "Cause", "Raised"]


def __dir__() -> list[str]:
    return list(__all__)  # see nodes.__dir__
