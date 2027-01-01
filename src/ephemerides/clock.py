"""Clock readings, and the patching of ``time`` and ``datetime``.

``install()`` replaces the clock functions and the date classes by equivalents
that hand out tracked values *only while a trace is active*; otherwise they
return what CPython would.  ``time.monotonic`` and friends are left alone: they
measure durations, which do not depend on when the program is launched.
"""

from __future__ import annotations

import collections
import ctypes
import datetime as _dt
import functools
import gc
import importlib
import importlib.util
import io
import sys
import threading
import time as _time
import types
from typing import Any, Callable

from .nodes import (
    EPOCH, EPOCH_UTC, LIN, STEP, UP, Clock, Local, Node, TzSource, TzTransitions, num, rdate, rdatetime,
    rdelta, rtime,
)
from .trace import PACKAGE_DIR, Trace, current, follow_threads, rt
from .values import (
    ATOMS, DOORS, FOLLOWED, REPLACED, TRACKED, WRAPPERS, ClockHooks, TInt, TStruct, _day_mono, _from_timestamp,
    lift, lifted, node_of, operand, ordinary, pin, plain, staircase, struct_from, to_str, wrap,
)

real = {name: getattr(_time, name) for name in
        ("time", "time_ns", "localtime", "gmtime", "ctime", "strftime", "mktime", "asctime",
         "sleep", "clock_gettime", "clock_gettime_ns", "tzset") if hasattr(_time, name)}
_real_ns = _time.time_ns

#: Readings made by these packages are bookkeeping (log records, timeouts,
#: random seeds, test durations), not program logic: they stay untracked.
EXEMPT = {
    "logging", "threading", "queue", "concurrent", "asyncio", "selectors", "subprocess", "socket",
    "multiprocessing", "random", "tempfile", "_pytest", "pytest", "pluggy", "xdist", "coverage",
    "hypothesis", "faulthandler", "cProfile", "timeit", "pdb", "pytest_timeout", "pytest_asyncio",
    "anyio", "trio", "importlib", "py_compile", "compileall", "secrets", "uuid", "pytest_cov",
    "pytest_rerunfailures", "pytest_benchmark", "execnet", "ephemerides",
}


class FrozenClockError(RuntimeError):
    """The program waits for time to pass while the clock is held still."""


own_reads = [0]  # how many times this package itself has asked the system
native_reads: Callable[[], int] = lambda: 0  # set when a counter is preloaded
_travelling: list[Any] = [()]  # the stack of time-machine, once it is loaded


def _reading() -> tuple[int, Trace | None]:
    """The instant, and the trace if whoever asks should get a tracked value."""
    tr = current()
    own_reads[0] += 1
    if tr is None or tr.closed or _travelling[0]:  # a clock set by the test does not depend on the launch
        return _real_ns() // 1000, None
    if tr.frozen is not None:
        us = tr.frozen
        if tr.reads > 200_000:
            raise FrozenClockError("clock read 200 000 times while frozen; use frozen=False")
    else:
        us = _real_ns() // 1000 + tr.shift
    if tr.passive:
        return us, None
    f = sys._getframe(1)
    while f is not None and f.f_code.co_filename.startswith(PACKAGE_DIR):
        f = f.f_back
    root = str(f.f_globals.get("__name__", "")).partition(".")[0] if f is not None else "logging"
    if f is None or root in EXEMPT and (rt.scan is not None or not _comes_back(root, f)):
        return us, None
    if tr.strangers:
        while f is not None:
            if id(f.f_code) in tr.strangers:
                unseen(tr.strangers[id(f.f_code)])
            f = f.f_back
    return us, tr


def _comes_back(root: str, f: Any) -> bool:
    """Whether a time read as bookkeeping may end up in the result after all."""
    if root == "uuid":
        return True
    if root != "logging" or f.f_code.co_name != "__init__":
        return False
    logger = None
    while f is not None and logger is None and f.f_globals.get("__name__") == "logging":
        me = f.f_locals.get("self")
        logger, f = me if hasattr(me, "handlers") else None, f.f_back
    if logger is None:  # a record made by hand
        return True
    while logger is not None:
        if any(map(_kept_in_memory, logger.handlers)):
            return True
        logger = logger.parent if logger.propagate else None
    return False


def _kept_in_memory(handler: Any) -> bool:
    """A log that the program can read again, unlike a file or a terminal."""
    if type(handler).__module__.startswith("_pytest"):
        return False
    stream = getattr(handler, "stream", None)
    return isinstance(stream, (io.StringIO, io.BytesIO)) or isinstance(getattr(stream, "buffer", None), io.BytesIO) \
        or any(c.__name__ in ("BufferingHandler", "QueueHandler") for c in type(handler).__mro__)


def _asked(f: Callable) -> Callable:
    """Native code may be the one asking (an extension calling ``time.time``).

    It gets an ordinary value, and the reading counts as an observation.
    """
    @functools.wraps(f)
    def ask(*args: Any, **kwargs: Any) -> Any:
        x = f(*args, **kwargs)
        if type(x) in ATOMS and current() is None:
            return x
        caller = sys._getframe(1)
        while caller is not None and caller.f_code.co_filename.startswith(PACKAGE_DIR):
            if id(caller.f_code) in DOORS:
                return ordinary(x)
            caller = caller.f_back
        return x
    return ask


def _seconds(us: int) -> float:
    return us / 1e6


def _nanoseconds(us: int) -> int:
    return us * 1000


def _utc_naive(us: int) -> rdatetime:
    return EPOCH + rdelta(microseconds=us)


def _in_zone(us: int, tz: Any) -> rdatetime:
    return (EPOCH_UTC + rdelta(microseconds=us)).astimezone(tz)


def _local_naive(us: int) -> rdatetime:
    local, t = real["localtime"], us // 1_000_000
    off = local(t).tm_gmtoff
    v = EPOCH + rdelta(microseconds=us, seconds=off)
    back = local(t - 86_400).tm_gmtoff - off
    if back > 0 and local(t - back).tm_gmtoff == off + back:  # second pass over a repeated hour
        return v.replace(fold=1)
    return v


def _local_node(c: Clock) -> Node:
    if TzTransitions.of(None).settled:
        return Node(_local_naive, (c,), LIN, (), 1, UP, "id")
    return Node(_local_naive, (c,), LIN, (TzSource(c, None),), 1, None, "id")


@_asked
def time() -> float:
    us, tr = _reading()
    if tr is None:
        return us / 1e6 if current() is not None else real["time"]()
    return wrap(us / 1e6, Node(_seconds, (tr.read(us),), LIN, (), 1e-6, UP, "id"))


@_asked
def time_ns() -> int:
    us, tr = _reading()
    if tr is None:
        return us * 1000 if current() is not None else real["time_ns"]()
    return wrap(us * 1000, Node(_nanoseconds, (tr.read(us),), LIN, (), 1000, UP, "id"))


@_asked
def clock_gettime(clk: int) -> float:
    if clk != getattr(_time, "CLOCK_REALTIME", 0):
        return real["clock_gettime"](clk)
    us, tr = _reading()
    if tr is None:
        return us / 1e6
    return wrap(us / 1e6, Node(_seconds, (tr.read(us),), LIN, (), 1e-6, UP, "id"))


def _unfollowed(tr: Trace | None, us: int) -> None:
    """The time goes into an instance of a class of the program."""
    if tr is not None:
        tr.observe("pin", Node(_utc_naive, (tr.read(us),), LIN, (), 1, UP, "id"), None, _utc_naive(us),
                   "clock read into a datetime subclass")


_genuine_now = rdatetime.__dict__["now"]


@_asked
def _now(cls: type, tz: Any = None) -> Any:
    us, tr = _reading()
    if tr is None or cls is not rdatetime:
        if current() is None:
            return _genuine_now.__get__(None, cls)(tz)
        v = _local_naive(us) if tz is None else _in_zone(us, tz)
        if cls is rdatetime:
            return v
        _unfollowed(tr, us)
        return cls(v.year, v.month, v.day, v.hour, v.minute, v.second, v.microsecond, v.tzinfo,
                   fold=v.fold)
    c = tr.read(us)
    n = _local_node(c) if tz is None else Node(_in_zone, (c, tz), LIN, (), 1, UP, "id")
    return wrap(n.ev(0), n)


@_asked
def _utcnow(cls: type) -> Any:
    us, tr = _reading()
    v = _utc_naive(us)
    if cls is not rdatetime:
        _unfollowed(tr, us)
        return cls(v.year, v.month, v.day, v.hour, v.minute, v.second, v.microsecond)
    if tr is None:
        return v
    return wrap(v, Node(_utc_naive, (tr.read(us),), LIN, (), 1, UP, "id"))


@_asked
def _today(cls: type) -> Any:
    us, tr = _reading()
    v = _local_naive(us).date()
    if tr is None:
        return v if cls is rdate else cls(v.year, v.month, v.day)
    w = _local_node(tr.read(us))
    day = wrap(v, staircase(rdatetime.date, w, "day", ".date()", mono=_day_mono(w)))
    if cls is not rdate:  # a class of the program: its instances cannot be followed, but the day is enough
        day = pin(day)
        return cls(day.year, day.month, day.day)
    return day


ClockHooks.now, ClockHooks.utcnow, ClockHooks.today = _now, _utcnow, _today


# -- the functional ``time`` API --------------------------------------------

def _struct(secs: Any, utc: bool) -> Any:
    name = "gmtime" if utc else "localtime"
    d, us = _datetime_for(secs, utc)
    if d is None or node_of(d) is None:
        return real[name](us / 1e6) if secs is None and current() is not None else (
            real[name]() if secs is None else real[name](plain(secs)))
    n = operand(d, current())
    return struct_from(n, real[name](plain(d).replace(tzinfo=None).timestamp()) if not utc
                       else real[name]((plain(d) - EPOCH).total_seconds() // 1), utc)


def _datetime_for(secs: Any, utc: bool) -> Any:
    """The datetime for ``secs``, or for the current instant, tracked if needed."""
    if secs is None:
        us, tr = _reading()
        if tr is None:
            return None, us
        c = tr.read(us)
        n = Node(_utc_naive, (c,), LIN, (), 1, UP, "id") if utc else _local_node(c)
        return wrap(n.ev(0), n), us
    if node_of(secs) is None:
        return None, None
    return _from_timestamp(rdatetime, secs, None, utc), None


@_asked
def localtime(secs: Any = None) -> Any:
    return _struct(secs, False)


@_asked
def gmtime(secs: Any = None) -> Any:
    return _struct(secs, True)


def _as_wall(t: Any) -> Any:
    """The tracked wall-clock datetime behind a struct, if intact."""
    if type(t) is TStruct and node_wall(t) is not None:
        n = t._wall
        return wrap(n.ev(0), n)
    return None


def node_wall(t: TStruct) -> Node | None:
    n = getattr(t, "_wall", None)
    return n if n is not None and n.trace is current() else None


def _tuple9(t: Any) -> tuple:
    return tuple(pin(x) for x in tuple(t)[:9])


@_asked
def strftime(fmt: Any, t: Any = None) -> str:
    if t is None:
        d, us = _datetime_for(None, False)
        if d is None:
            return real["strftime"](fmt) if current() is None else real["strftime"](
                fmt, real["localtime"](us / 1e6))
        return d.strftime(fmt)
    d = _as_wall(t)
    if d is not None:
        return d.strftime(fmt)
    if type(t) is TStruct or type(t) is tuple:
        return lift(lambda f, *x: real["strftime"](f, x), fmt, *tuple(t)[:9], op="strftime")
    return real["strftime"](pin(fmt), t)


@_asked
def mktime(t: Any) -> float:
    d = _as_wall(t)
    if d is not None and node_of(d) is not None:
        return d.replace(microsecond=0).timestamp()
    if type(t) in (TStruct, tuple):
        return lift(lambda *x: real["mktime"](x), *tuple(t)[:9], op="mktime")
    return real["mktime"](t)


def timegm(f: Any) -> Any:
    """``calendar.timegm`` counts the seconds of a date, field by field: the same number, seen as a whole."""
    def call(t: Any) -> Any:
        d = _as_wall(t)
        return f(t) if d is None or node_of(d) is None else (d - EPOCH) // rdelta(seconds=1)
    return call


@_asked
def asctime(t: Any = None) -> str:
    if t is None:
        t = _struct(None, False)
    if type(t) in (TStruct, tuple):
        return lift(lambda *x: real["asctime"](x), *tuple(t)[:9], op="asctime")
    return real["asctime"](t)


@_asked
def ctime(secs: Any = None) -> str:
    return asctime(_struct(secs, False))


def sleep(secs: Any) -> None:
    tr = current()
    if tr is not None and tr.frozen is not None:
        tr.frozen += int(plain(secs) * 1e6)  # frozen time only moves when asked to
        return
    real["sleep"](pin(secs))


def _genuine(f: Any) -> Any:
    """Call native code that wants the original objects in the modules."""
    def call(*args: Any) -> Any:
        for name in _PATCHED_TIME:
            if name in real:
                setattr(_time, name, real[name])
        _edit_classes(_GENUINE)
        try:
            return f(*args)
        finally:
            for name, g in _PATCHED_TIME.items():
                if name in real:
                    setattr(_time, name, g)
            _edit_classes(_OURS)
    return call


def _adopt_time_machine() -> None:
    """time-machine edits the C functions of ``datetime``: let it find them."""
    if "_time_machine" not in sys.modules and importlib.util.find_spec("_time_machine") is None:
        return
    native = _genuine(importlib.import_module)("_time_machine")

    def watched(f: Any) -> Any:
        inner = _genuine(f)

        def call(*args: Any) -> Any:
            before = native_reads()
            result = inner(*args)
            own_reads[0] += native_reads() - before
            module = sys.modules.get("time_machine")
            for name in ("traveller_stack", "coordinates_stack"):
                if isinstance(getattr(module, name, None), list):
                    _travelling[0] = getattr(module, name)
            return result
        return call

    for name in dir(native):
        f = getattr(native, name)
        if callable(f) and not name.startswith("__"):
            setattr(native, name, watched(f))


def _adopt_freezegun(swap: dict[int, Any]) -> None:
    """freezegun recognises the objects it must replace by identity."""
    api = sys.modules.get("freezegun.api")
    known = getattr(api, "_real_time_object_ids", None)
    if isinstance(known, set):
        known.update(id(new) for old, new in swap.items() if old in known)
        getattr(api, "_GLOBAL_MODULES_CACHE", {}).clear()


def tzset() -> None:
    """Changes the local zone.  Also reads the clock, only to pick ``time.tzname``."""
    before = native_reads()
    real["tzset"]()
    own_reads[0] += native_reads() - before
    Local.look()


def faked() -> bool:
    """True while a test tool imposes its own clock."""
    if not installed:
        with _installing:  # half-installed, our own clock would look like somebody else's
            pass
    return bool(_travelling[0]) or _dt.datetime is not rdatetime


_OURS = {c: {name: classmethod(f) for name, f in table.items()} for c, table in REPLACED.items()}
_GENUINE = {c: {name: c.__dict__[name] for name in table} for c, table in REPLACED.items()}


def _edit_classes(methods: dict[type, dict[str, Any]]) -> None:
    """Change ``datetime.now`` in the class itself.

    ``datetime.datetime`` remains the genuine class: code that compares types,
    and native code that knows no other, goes on working.
    """
    for c, table in methods.items():
        gc.get_referents(c.__dict__)[0].update(table)
        ctypes.pythonapi.PyType_Modified(ctypes.py_object(c))


_PATCHED_TIME = {f.__name__: f for f in
                 (time, time_ns, clock_gettime, localtime, gmtime, strftime, mktime, asctime, ctime, sleep, tzset)}
installed = False
_installing = threading.RLock()
_BuiltinType = type(len)


def ours(f: Any) -> Any:
    """Our version of a genuine clock function or class kept since before we came.

    ``def f(now=time.time)``, ``field(default_factory=datetime.now)``, a table
    of functions…: these never look the name up again.
    """
    if type(f) is _BuiltinType:
        me, name = f.__self__, f.__name__
        if me is _time:
            return _PATCHED_TIME.get(name) if real.get(name) is f else None
        if isinstance(me, type) and me in WRAPPERS:
            if name in FOLLOWED.get(me, ()):
                return types.MethodType(FOLLOWED[me][name], me)
            return getattr(me, name) if any(name in REPLACED.get(c, ()) for c in me.__mro__) else None
        if isinstance(me, type) and name in ("now", "utcnow", "today"):  # inherited by a class of the program
            if issubclass(me, rdatetime):
                return functools.partial(_utcnow if name == "utcnow" else _now, me)
            if issubclass(me, rdate):
                return functools.partial(_today, me)
        return None
    return _DATES.get(f) if isinstance(f, type) else None


_DATES = {c: WRAPPERS[c] for c in (rdatetime, rdate, rtime, rdelta)}
holders: dict[int, Any] = {}  # native objects that keep a genuine clock out of our reach


def _reclaim() -> None:
    """Replace the genuine clocks that code we cannot rewrite would call.

    That code is native, or was generated without a source (``dataclasses``).
    """
    everything = gc.get_objects()
    kept = [f for f in everything if type(f) is _BuiltinType and ours(f) is not None]
    new = {id(f): ours(f) for f in kept}
    for f in everything:  # the others are rewritten, see call_target
        if type(f) is types.FunctionType and f.__closure__ and f.__code__.co_filename.startswith("<"):
            for cell in f.__closure__:
                try:
                    if id(cell.cell_contents) in new:
                        cell.cell_contents = new[id(cell.cell_contents)]
                except ValueError:  # still empty
                    pass
    del everything
    mine = {id(kept), id(real)}
    for o in gc.get_referrers(*kept):
        t = type(o)
        if id(o) in mine or t in (types.FrameType, types.CellType, tuple, set, frozenset, types.ModuleType):
            continue
        try:
            if t is dict:
                if "__doc__" not in o:  # neither a module nor a class
                    o.update({k: new[id(v)] for k, v in o.items() if id(v) in new})
            elif t is list:
                o[:] = [new.get(id(v), v) for v in o]
            elif t is collections.defaultdict:
                o.default_factory = new.get(id(o.default_factory), o.default_factory)
            elif t.__flags__ & _HEAP_TYPE:  # defined in Python, or by an extension
                for name in {*getattr(o, "__dict__", ()),
                             *(n for c in t.__mro__ for n in _slots(c))}:
                    f = getattr(o, name, None)
                    if id(f) in new:
                        object.__setattr__(o, name, new[id(f)])
        except (AttributeError, TypeError):
            pass
        if t.__module__.partition(".")[0] not in sys.stdlib_module_names and any(
                id(v) in new for v in gc.get_referents(o)):
            holders[id(o)] = o


_HEAP_TYPE = 1 << 9


def _slots(c: type) -> tuple:
    names = c.__dict__.get("__slots__", ())
    return (names,) if isinstance(names, str) else tuple(names)


def _another_process(event: str, args: tuple) -> None:
    if event in _SPAWNING:
        unseen("another program was started: it may look at the clock")


_SPAWNING = {"subprocess.Popen", "os.posix_spawn", "os.fork", "os.forkpty", "os.system", "os.exec"}


def unseen(why: str) -> None:
    """The time may have been asked behind our back: promise nothing."""
    tr = current()
    if tr is not None and not tr.closed and rt.scan is None:  # ``scan`` counts what native code asks
        tr.bucket.incomplete = tr.bucket.incomplete or why


def install() -> None:
    """Patch the clock in the whole process, including modules already imported."""
    if not installed:
        with _installing:
            _install()


def _install() -> None:
    global installed
    if installed:
        return
    if faked():
        raise RuntimeError("cannot start following the clock while freezegun or time-machine is active")
    swap: dict[int, Any] = {}
    for name, f in _PATCHED_TIME.items():
        if name in real:
            f.__module__ = "time"
            swap[id(real[name])] = f
            setattr(_time, name, f)
    _edit_classes(_OURS)
    follow_threads()
    sys.addaudithook(_another_process)
    _adopt_time_machine()
    _adopt_freezegun(swap)
    skip = {"datetime", "_datetime", "_pydatetime", "time", "builtins", "sys", "zoneinfo._zoneinfo"}
    for name, mod in list(sys.modules.items()):
        if mod is None or name in skip or name.startswith("ephemerides"):
            continue
        d = getattr(mod, "__dict__", None)
        if not isinstance(d, dict):
            continue
        for key, val in list(d.items()):
            new = swap.get(id(val))
            if new is not None and not key.startswith("__"):
                try:
                    setattr(mod, key, new)
                except (AttributeError, TypeError):
                    pass
    _reclaim()
    installed = True


__all__ = ["install", "FrozenClockError", "EXEMPT", "real", "TInt", "TRACKED", "WRAPPERS", "STEP",
           "lifted", "num", "to_str"]


def __dir__() -> list[str]:
    return ["install"]  # see nodes.__dir__
