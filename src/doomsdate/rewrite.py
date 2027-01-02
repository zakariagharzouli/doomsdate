"""Source rewriting: keep track of values across the few C-level blind spots.

Python operators call our classes back, but native code reads what it is given:
the arguments of C functions, and what Python functions called *from* C return.
The transformer puts small helpers at both ends, and on the operations made on
text (f-strings, ``%``).  They behave identically and stay out of the way when
no trace is active.

The guarantee sought is conservative: a value reaching code that we cannot
follow is *pinned*, i.e. the execution is only declared unchanged for launch
instants at which that value would have been the same.
"""

from __future__ import annotations

import __future__
import ast
import atexit
import builtins
import calendar
import collections
import contextlib
import contextvars
import copy
import ctypes
import functools
import gc
import hashlib
import importlib.machinery as machinery
import importlib.util
import itertools
import linecache
import marshal
import math
import operator
import os
import re
import sys
import time
import types
import weakref
import zlib
from datetime import tzinfo
from typing import Any, Callable, Iterator

from .clock import holders, ours, timegm, unseen
from .nodes import EVERY, LIN
from .trace import PACKAGE_DIR, current, rt
from .values import (
    ATOMS, DOORS, TRACKED, WRAPPERS, TDateTime, TFloat, TInt, TStr, _native, consume, contains, door, emptied, format_map,
    format_value, fstring, join, lift, lookup_key, ordinary, percent, pin, plain, str_format, to_float, to_int, to_repr, to_round, to_sign, to_str,
)

VERSION = "20"

# --------------------------------------------------------------------------
# Runtime helpers
# --------------------------------------------------------------------------

_FunctionType, _MethodType = types.FunctionType, types.MethodType
_BuiltinType = types.BuiltinFunctionType


def _len(x: Any) -> Any:
    return lift(len, x, op="len") if type(x) is TStr else len(x)


_BASE_OF = {ours_: genuine for genuine, ours_ in WRAPPERS.items()}


def _type(*a: Any, **k: Any) -> Any:
    if len(a) == 1 and not k:
        t = type(a[0])
        return _BASE_OF.get(t, t)
    return type(*a, **k)


def _lifter(f: Callable) -> Callable:
    def call(*a: Any, **k: Any) -> Any:
        if k:
            return f(*[pin(x) for x in a], **{n: pin(x) for n, x in k.items()})
        return lift(f, *a, op=f.__name__)
    return call


SUMMARIES: dict[Any, Callable] = {
    int: to_int, float: to_float, str: to_str, repr: to_repr, round: to_round,
    format: format_value, len: _len, type: _type,
    ord: _lifter(ord), chr: _lifter(chr), hex: _lifter(hex), oct: _lifter(oct), bin: _lifter(bin),
    ascii: _lifter(ascii),
}
SUMMARIES[math.copysign] = to_sign
for _name in dir(math):
    _f = getattr(math, _name)
    if isinstance(_f, _BuiltinType) and _name not in ("floor", "ceil", "trunc", "copysign"):
        SUMMARIES[_f] = _lifter(_f)

#: Callables that store, move or compare references through Python protocols.
_CARRIER_FUNCTIONS = {
    getattr(builtins, n) for n in
    ("isinstance", "issubclass", "id", "callable", "getattr", "setattr", "hasattr", "delattr", "iter",
     "next", "abs", "min", "max", "sum", "any", "all", "sorted", "hash", "divmod", "vars", "dir",
     "__build_class__", "aiter", "anext", "locals", "globals", "breakpoint")
} | {math.floor, math.ceil, math.trunc} | {  # these look at the frame that calls them, or at the processor's clock
    getattr(m, n) for m, names in (
        (sys, ("_getframe", "_getframemodulename", "exc_info", "exception")),
        (time, ("monotonic", "monotonic_ns", "perf_counter", "perf_counter_ns", "process_time", "process_time_ns",
                "thread_time", "thread_time_ns")),
    ) for n in names if hasattr(m, n)}
_CARRIER_MODULES = {
    "_operator", "_heapq", "_bisect", "_functools", "itertools", "_weakref", "_thread", "_contextvars",
    "_collections", "_abc", "gc", "_asyncio", "_queue", "_typing", "types", "atexit", "_signal",
    "_warnings", "_tracemalloc",
}
_CARRIER_TYPES = {
    list, dict, set, frozenset, tuple, enumerate, zip, map, filter, reversed, slice, object, property,
    staticmethod, classmethod, super, bool, types.MappingProxyType, collections.deque,
    collections.OrderedDict, collections.defaultdict, contextvars.ContextVar, contextvars.Context,
    functools.partial,
    types.GeneratorType, types.CoroutineType, types.SimpleNamespace, types.MethodType,
    itertools.chain, itertools.cycle, itertools.repeat, itertools.count, itertools.islice,
}
#: Python modules left as they are that only store and hand over what they get.
#: The others end up giving it to native code: they receive ordinary values.
_CARRIERS = {
    "collections", "_collections_abc", "functools", "contextlib", "dataclasses", "enum", "types", "typing", "abc",
    "copy", "operator", "weakref", "heapq", "bisect", "asyncio", "concurrent", "threading", "queue", "inspect",
    "numbers", "importlib", "attr", "attrs", "typing_extensions", "pluggy", "greenlet", "gevent", "doomsdate",
    "builtins", "contextvars", "datetime", "time", "__main__", "_pytest", "pytest",
}


@functools.lru_cache(None)
def _is_pinned(module: Any) -> bool:
    root = module.partition(".")[0] if isinstance(module, str) else ""
    return bool(root) and root not in _CARRIERS and not wanted(module)


_builtin_kind: dict[Any, Any] = {}
_function_kind: dict[int, tuple] = {}  # by identity: two equal functions may live in different modules


#: Native code that is asked for the time in words, with no call to ``time`` that we could see.
_NOW_NAMES = {"generate_time_safe", "UuidCreate", "now", "today", "utcnow", "localtime", "gmtime", "get_current_time"}
_NOW_WORDS = {"now", "today"}
_NOW_SQL = re.compile(r"\bnow\b|\bcurrent_(date|time)|\b(date|time|datetime|unixepoch|julianday)\s*\(\s*\)", re.I)


def home(x: Any) -> str:
    """Name of the module where something was defined; some extensions put the module itself there."""
    name = getattr(x, "__module__", None)
    if type(name) is not str:
        name = getattr(name, "__name__", None)
    return name if type(name) is str else ""


def _asks_the_time(f: Callable, args: tuple, kwargs: dict) -> bool:
    if issubclass(type(f), type) and all(next(c for c in f.__mro__ if name in c.__dict__).__module__ == "builtins"
                                   for name in ("__new__", "__init__")):
        return False  # a kind of ``str``, for one: it may well say "today"
    me = getattr(f, "__self__", None)
    if id(me) in holders and holders[id(me)] is me or getattr(f, "__name__", "") in _NOW_NAMES:
        return True
    sql = "sqlite3" in (home(f) or home(type(me)))
    for x in (*args, *kwargs.values()):
        for y in x if type(x) in (list, tuple) and len(x) < 10 else (x,):
            if type(y) is str and (len(y) < 8 and y.strip().lower() in _NOW_WORDS or sql and _NOW_SQL.search(y)):
                return True
    return False


_familiar: dict[str, bool] = {}


def _is_familiar(f: Callable) -> bool:
    """Whether native code belongs to the standard library, whose uses of the clock are all known."""
    name = home(f) or home(type(getattr(f, "__self__", f)))
    known = _familiar.get(name)
    if known is None:
        top = name.partition(".")[0]
        known = _familiar[name] = top in sys.stdlib_module_names and "sqlite3" not in top and top != "_uuid"
    return known


def _opaque(f: Callable) -> Callable:
    """Call native code, which gets ordinary values only."""
    if not _is_familiar(f):
        return _foreign(f)

    @door
    def call(*a: Any, **k: Any) -> Any:
        tr = current()
        if tr is not None and tr.reads:
            a = tuple([x if type(x) in ATOMS else ordinary(x) for x in a])
            if k:
                k = {n: ordinary(x) for n, x in k.items()}
        return f(*a, **k) if k else f(*a)  # some extensions refuse even an empty ``**k``
    return call


def _foreign(f: Callable) -> Callable:
    """The same for an extension module, which may also look at the clock by itself."""
    @door
    def call(*a: Any, **k: Any) -> Any:
        tr = current()
        if tr is not None:
            if tr.reads:
                a = tuple([x if type(x) in ATOMS else ordinary(x) for x in a])
                if k:
                    k = {n: ordinary(x) for n, x in k.items()}
                emptied((*a, *k.values(), getattr(f, "__self__", None)))
            if _asks_the_time(f, a, k):
                unseen(f"{getattr(f, '__qualname__', f)} may ask the system for the time")
        # Wrappers made by SWIG import their neighbours from the package of the calling frame.
        return _FunctionType(_RELAY, sys._getframe(1).f_globals)(f, a, k)
    return call


_relay = door(lambda f, a, k: f(*a, **k) if k else f(*a))
_RELAY = _relay.__code__


def _handing(f: Callable) -> Callable:
    """Native code that calls its arguments: ``reduce(max, …)``, ``groupby(…, str.lower)``."""
    def call(*a: Any, **k: Any) -> Any:
        return f(*[call_target(x) if isinstance(x, _NATIVE) else _natively_drawn(x) for x in a], **k)
    return call


# Iterating over a native object (rows of a query, ``csv.reader``) runs native
# code that may call Python functions, and reads what they return.
_QUIET, _SCRIPTED, _LOUD = 0, 1, 2
_iteration: dict[type, int] = {}
_HANDS_OVER = {"builtins", "itertools", "collections", "_collections", "_collections_abc", "types", "_queue"}


def _iteration_kind(t: type) -> int:
    kind = _QUIET
    for c in t.__mro__:
        f = c.__dict__.get("__iter__")
        if f is not None:
            if isinstance(f, _FunctionType):
                kind = _SCRIPTED
            elif c.__module__ not in _HANDS_OVER:
                kind = _LOUD
            break
    if kind and hasattr(t, "keys"):  # dict(x) and {**x} do not iterate over mappings
        kind = _QUIET
    _iteration[t] = kind
    return kind


@door
def _drawn(x: Any) -> Iterator:
    for y in x:
        yield y


def _natively_drawn(x: Any) -> Any:
    t = type(x)
    kind = _iteration.get(t)
    return _drawn(x) if (_iteration_kind(t) if kind is None else kind) == _LOUD else x


def iterated(x: Any) -> Any:
    """``for y in x`` is rewritten to ``for y in iterated(x)``; ``*x`` and unpacking alike."""
    if not rt.live:
        return x
    t = type(x)
    kind = _iteration.get(t)
    if kind is None:
        kind = _iteration_kind(t)
    return x if kind == _QUIET else _natively_drawn(iter(x) if kind == _SCRIPTED else x)


def _drawing(f: Callable, first: int = 0, last: int | None = None, alone: bool = False) -> Callable:
    """``f`` iterates at once over its arguments ``first:last`` (``alone``: when it has only one)."""
    def call(*a: Any, **k: Any) -> Any:
        if alone and len(a) != 1:
            return f(*a, **k)
        for x in a[first:last]:
            if _iteration.get(type(x)) != _QUIET:
                return f(*a[:first], *map(iterated, a[first:last]), *(a[last:] if last else ()), **k)
        return f(*a, **k)
    return call


def _lazily_drawing(f: Callable) -> Callable:
    return lambda *a, **k: f(*map(_natively_drawn, a), **k)


_builtin_kind.update({f: _drawing(f, 0, 1) for f in (list, tuple, set, frozenset, dict, sorted, sum, any, all, enumerate)})
_builtin_kind.update({min: _drawing(min, alone=True), max: _drawing(max, alone=True), zip: _drawing(zip),
                      map: _drawing(map, 1), filter: _drawing(filter, 1), next: _lazily_drawing(next)})
_DRAWING_METHODS = {
    "extend", "extendleft", "update", "union", "intersection", "difference", "symmetric_difference", "fromkeys",
    "difference_update", "intersection_update", "symmetric_difference_update", "from_iterable",
}


_NATIVE = (_BuiltinType, type, types.MethodDescriptorType, types.WrapperDescriptorType, types.MethodWrapperType)
_HANDING = {functools.reduce, itertools.accumulate, itertools.starmap, itertools.filterfalse, itertools.takewhile,
            itertools.dropwhile, itertools.groupby}


def _bare(f: Callable) -> Callable:
    """Functions which hand over objects, but use numbers (delays) themselves."""
    def call(*a: Any, **k: Any) -> Any:
        return f(*[pin(x) if type(x) in _BARE else x for x in a],
                 **{n: pin(x) if type(x) in _BARE else x for n, x in k.items()})
    return call


_BARE = (TInt, TFloat, TStr)
_Cached = type(functools.lru_cache(None)(lambda: 0))
_PATIENT = {"_pytest", "pytest", "threading", "queue", "asyncio", "concurrent", "greenlet", "gevent"}


def returned(x: Any) -> Any:
    """``return x`` is rewritten to ``return returned(x)``, and ``yield`` alike.

    A value returned to native code (a callback of ``re.sub``, a generator given
    to ``writelines``, ``__str__`` called by ``print``) is read there.
    """
    t = type(x)
    if t in ATOMS or t not in TRACKED and not issubclass(t, _BOXES):
        return x
    try:
        caller = sys._getframe(2)
    except ValueError:  # first function of a thread
        return x
    if id(caller.f_code) in DOORS or _is_pinned(caller.f_globals.get("__name__")):
        return ordinary(x)
    return x


_BOXES = (list, tuple, dict, set, frozenset, map, filter, zip)


def _string_method(f: Any) -> Callable:
    name, me = f.__name__, f.__self__
    if name == "join":
        return lambda it: join(me, iterated(it))
    if name == "format":
        return lambda *a, **k: str_format(me, *a, **k)
    if name == "format_map":
        return lambda m: format_map(me, m)

    def call(*a: Any, **k: Any) -> Any:
        if k or any(type(x) not in ATOMS and type(x) not in TRACKED for x in a):
            return _opaque(f)(*a, **k)
        if not any(type(x) in TRACKED for x in a):
            return f(*a)
        return lift(getattr(str, name), me, *a, op="." + name)
    return call


def _class_kind(c: type) -> bool:
    """True when calling the class ends in C code that reads its arguments."""
    if c in _CARRIER_TYPES or issubclass(c, BaseException):
        return issubclass(c, SystemExit)
    if c.__module__ in _CARRIER_MODULES:
        return False
    if _is_pinned(home(c)):
        return True
    if type(c) is not type and not isinstance(c.__call__, types.MethodWrapperType):
        return False
    return not (isinstance(c.__init__, _FunctionType) or isinstance(c.__new__, _FunctionType))


def call_target(f: Any) -> Any:
    """``f(...)`` is rewritten to ``call_target(f)(...)``."""
    if not rt.live:
        return f
    t = type(f)
    if t is _MethodType:
        f0 = f.__func__
        if type(f0) is not _FunctionType:  # Cython, for one
            inner = call_target(f0)
            return f if inner is f0 else _MethodType(inner, f.__self__)
    elif t is _FunctionType:
        f0 = f
    elif issubclass(t, _BuiltinType):
        me = f.__self__
        if me is None or type(me) is types.ModuleType:
            kind = _builtin_kind.get(f)
            if kind is None and me is time and ours(f) is not None:
                kind = _builtin_kind[f] = ours(f)
            if kind is None:
                if f in SUMMARIES:
                    kind = SUMMARIES[f]
                elif f in _HANDING:
                    kind = _handing(f)
                elif f in _CARRIER_FUNCTIONS or f.__module__ in _CARRIER_MODULES:
                    kind = False
                else:
                    kind = _opaque(f)
                _builtin_kind[f] = kind
            return kind or f
        tm = type(me)
        if f.__name__ == "get" and isinstance(me, dict):
            return _dict_get(f)
        if tm in _CARRIER_TYPES or isinstance(me, type) and me in _CARRIER_TYPES:
            return _lazily_drawing(f) if f.__name__ in _DRAWING_METHODS else f
        if tm is str:
            return _string_method(f)
        if tm is type or isinstance(me, type):
            return ours(f) or _opaque(f)
        if f.__name__ in ("utcoffset", "dst", "tzname") and isinstance(me, tzinfo):
            return _zone_method(f)
        if tm in WRAPPERS and f.__name__ in ("replace", "__replace__"):
            return _replacing(f)
        for base in tm.__mro__:
            if base in _CARRIER_TYPES and base is not object:
                return f
        return _opaque(f)
    elif issubclass(t, type):
        kind = _builtin_kind.get(f)
        if kind is None:
            for c in (*f.__mro__, type(f)):  # its constructor may be inherited
                follow(home(c))
            kind = SUMMARIES.get(f) or ours(f) or (
                _handing(f) if f in _HANDING else _lazily_drawing(f) if f.__module__ in ("itertools", "collections")
                else _opaque(f) if _class_kind(f) else False)
            _builtin_kind[f] = kind
        return kind or f
    elif issubclass(t, ctypes._CFuncPtr):
        # A ctypes callback may retain a builtin clock captured before install().
        # Its raw return value cannot carry clock provenance across the C ABI.
        if any(type(x) is _BuiltinType and ours(x) is not None for x in gc.get_referents(f)):
            unseen("a native callback retained an untracked clock")
        return _opaque(f)
    elif t is functools.partial:
        inner = call_target(f.func)
        return f if inner is f.func else functools.partial(inner, *f.args, **f.keywords)
    elif t is _Descriptor or t is _Slot:  # str.upper, int.__add__, …
        return _unbound(f)
    elif t is _Cached:  # its key would be observed anyway
        return _bare(f)
    elif t is types.MethodWrapperType and f.__objclass__ in _KEEPS:  # super().__init__(message)
        return _drawing(f, 0, 1) if f.__name__ == "__init__" and f.__objclass__ in (list, dict, set) else f
    else:
        kind = _instance_kind.get(t)
        if kind is None:  # instances of C classes: JSON encoders, regex scanners…
            kind = _instance_kind[t] = (isinstance(getattr(t, "__call__", None), _Slot) and t not in _CARRIER_TYPES
                                        and t.__module__ not in _CARRIER_MODULES | {"functools", "operator"})
        return _opaque(f) if kind else f
    known = _function_kind.get(id(f0.__code__))
    if known is None:
        name = f0.__globals__.get("__name__", "")
        if name == "__main__" or isinstance(name, str) and wanted(name):
            instrument_function(f0)
        known = _function_kind[id(f0.__code__)] = (
            f0 is calendar.timegm and timegm or _is_pinned(name) or (str(name).partition(".")[0] in _PATIENT
                                 and not str(name).startswith("_pytest.assertion") and _bare), f0.__code__)
    pinned = known[0]
    return f if pinned is False else _opaque(f) if pinned is True else pinned(f)


_KEEPS = _CARRIER_TYPES | {c for c in vars(builtins).values() if isinstance(c, type) and issubclass(c, BaseException)
                           and c is not SystemExit}
_Descriptor, _Slot = types.MethodDescriptorType, types.WrapperDescriptorType
_instance_kind: dict[type, bool] = {}


def _replacing(f: Any) -> Callable:
    """``EPOCH.replace(year=y)``: an ordinary date, a followed year."""
    def call(*a: Any, **k: Any) -> Any:
        if any(type(x) in TRACKED for x in (*a, *k.values())):
            return WRAPPERS[type(f.__self__)]._make(f.__self__, None).replace(*a, **k)
        return f(*a, **k)
    return call


def _zone_method(f: Any) -> Callable:
    """``tz.utcoffset(t)`` is ``t.utcoffset()``, which is followed."""
    def call(t: Any) -> Any:
        if type(t) is not TDateTime:
            return f(t)
        return getattr(t if t.tzinfo is f.__self__ else t.replace(tzinfo=f.__self__), f.__name__)()
    return call


def _dict_get(f: Any) -> Callable:
    def get(key: Any, *default: Any) -> Any:
        return f(lookup_key(key, f.__self__) if type(key) in TRACKED else key, *default)
    return get


def _dict_method(f: Any) -> Callable:
    """``dict.get(self, day)`` in a subclass of ``dict``."""
    def call(me: Any, key: Any, *default: Any) -> Any:
        if type(key) not in TRACKED or not isinstance(me, dict):
            return f(me, key, *default)
        return member(key, dict.keys(me)) if f.__name__ == "__contains__" else \
            f(me, lookup_key(key, dict.keys(me)), *default)
    return call


def _unbound(f: Any) -> Callable:
    """A method of a C class taken from the class: ``map(str.strip, …)``."""
    if f.__objclass__ is dict and f.__name__ in ("get", "__contains__", "__getitem__"):
        return _dict_method(f)
    if f.__objclass__ in _CARRIER_TYPES:
        return f

    def call(*a: Any, **k: Any) -> Any:
        if a and type(a[0]) in TRACKED:
            return call_target(getattr(a[0], f.__name__))(*a[1:], **k)
        return _opaque(f)(*a, **k)
    return call


def follow(name: Any) -> None:
    """Instrument the module of a callee that was imported before we came."""
    if not isinstance(name, str) or name in _done or not wanted(name):
        return
    mod = sys.modules.get(name)
    if mod is not None and not instrument_module(mod):
        _done.add(name)  # no source: nothing to do, do not try again


def index(i: Any) -> Any:
    """``x[i]`` is rewritten to ``x[index(i)]``."""
    if type(i) in TRACKED:
        return pin(i, "used as an index")
    return i


def modulo(a: Any, b: Any) -> Any:
    if rt.live:
        t = type(a)
        if t is str or t is TStr:
            return percent(a, b)
        if t is bytes or t is bytearray:
            return consume(operator.mod, a, ordinary(b))
    return a % b


def path_part(x: Any) -> Any:
    """``a / x`` is rewritten to ``a / path_part(x)``: the only division a string takes part in."""
    return pin(x, "part of a path") if type(x) is TStr else x


def source(text: Any, mode: str, caller: Any = None) -> Any:
    """Text given to ``exec``, ``eval`` or ``compile``: follow what it does too."""
    text = pin(text)
    if not rt.live or not isinstance(text, (str, bytes)):
        return text
    if caller is None:
        caller = sys._getframe(1).f_code.co_flags & _FUTURE
    try:
        tree = ast.parse(text.lstrip(" \t") if isinstance(text, str) and mode == "eval" else text, "<string>", mode)
        return _mark(compile(transform(tree), "<string>", mode, caller, dont_inherit=True))
    except (SyntaxError, ValueError, RecursionError, TypeError):
        return text  # let the genuine function complain


def _compile(text: Any, filename: Any, mode: Any, flags: int = 0, dont_inherit: bool = False,
             optimize: int = -1, **more: Any) -> Any:
    if not dont_inherit:
        flags |= sys._getframe(1).f_code.co_flags & _FUTURE
    args = (pin(filename), pin(mode), flags, True, optimize)
    if rt.live and not more and mode in ("exec", "eval") and not flags & ~_FUTURE:
        try:
            tree = text if isinstance(text, ast.AST) else ast.parse(pin(text), args[0], mode)
            return _mark(compile(transform(copy.deepcopy(tree) if tree is text else tree), *args))
        except (SyntaxError, ValueError, RecursionError, TypeError):
            pass
    return compile(ordinary(text), *args, **more)


def _power(base: Any, exp: Any, mod: Any = None) -> Any:
    return base ** exp if mod is None else lift(pow, base, exp, mod, op="pow", may_raise=True)


_FUTURE = functools.reduce(operator.or_, (getattr(__future__, n).compiler_flag for n in __future__.all_feature_names))
SUMMARIES[compile] = _compile


def _under_another_name(run: Callable) -> Callable:
    """``exec`` and ``eval`` work on the variables of whoever calls them (``six`` defines functions in this way)."""
    def call(text: Any, *a: Any, **k: Any) -> Any:
        frame = sys._getframe(1)
        text = source(text, run.__name__, frame.f_code.co_flags & _FUTURE)
        names = dict(zip(("globals", "locals"), a)) | k
        if names.get("globals") is not None or len(a) > 2:
            return run(text, *a, **k)
        inside = names.get("locals")
        if inside is None:
            inside = frame.f_locals
            if frame.f_code.co_flags & 1:  # variables of a function: a copy
                inside = dict(inside)
        more = {n: x for n, x in k.items() if n not in ("globals", "locals")}
        return run(text, frame.f_globals, inside, **more)
    return call


SUMMARIES[exec], SUMMARIES[eval] = _under_another_name(exec), _under_another_name(eval)
SUMMARIES[pow] = _power


def member(x: Any, box: Any) -> bool:
    if rt.live and (type(x) in TRACKED or type(box) in TRACKED):
        return contains(x, box)
    return x in (box if hasattr(type(box), "__contains__") else iterated(box))


_Member = types.MemberDescriptorType
_setters: dict[tuple[type, str], bool] = {}


def _reads_attribute(t: type, name: str) -> bool:
    """Whether ``x.name = v`` hands ``v`` to native code, which looks into it."""
    for c in t.__mro__:
        f = c.__dict__.get("__setattr__")
        if f is not None and c is not object:
            if isinstance(f, _FunctionType) or c.__module__ in ("builtins", *_CARRIER_MODULES):
                break
            return True
    for c in t.__mro__:
        if name in c.__dict__:
            d = type(c.__dict__[name])
            return hasattr(d, "__set__") and d is not property and d is not _Member \
                and not isinstance(d.__set__, _FunctionType) and c.__module__ not in ("builtins", *_CARRIER_MODULES)
    return False


def _reads_item(t: type) -> bool:
    for c in t.__mro__:
        if "__setitem__" in c.__dict__:
            return not (isinstance(c.__dict__["__setitem__"], _FunctionType) or c in _CARRIER_TYPES
                        or c.__module__ in ("builtins", *_CARRIER_MODULES))
    return False


def put_attribute(v: Any, x: Any, name: str) -> None:
    """``x.name = v``"""
    if type(v) not in ATOMS and rt.live:
        key = (type(x), name)
        reads = _setters.get(key)
        if reads is None:
            reads = _setters[key] = _reads_attribute(*key)
        if reads:
            v = ordinary(v)
    setattr(x, name, v)


def put_item(v: Any, x: Any, key: Any) -> None:
    """``x[key] = v``"""
    if type(v) not in ATOMS and rt.live and type(x) is not dict and type(x) is not list:
        reads = _setters.get((type(x), ""))
        if reads is None:
            reads = _setters[type(x), ""] = _reads_item(type(x))
        if reads:
            v = ordinary(v)
    x[key] = v


def _setattr(x: Any, name: str, v: Any, /) -> None:
    put_attribute(v, x, pin(name))


SUMMARIES[setattr] = _setattr
_IN_PLACE = {ast.Add: "iadd", ast.Sub: "isub", ast.Mult: "imul", ast.Div: "itruediv", ast.FloorDiv: "ifloordiv",
             ast.Pow: "ipow", ast.LShift: "ilshift", ast.RShift: "irshift", ast.BitOr: "ior", ast.BitXor: "ixor",
             ast.BitAnd: "iand", ast.MatMult: "imatmul"}

HELPERS: dict[str, Callable] = {
    "__eph_f__": call_target, "__eph_i__": index, "__eph_m__": modulo, "__eph_p__": path_part,
    "__eph_in__": member, "__eph_s__": fstring, "__eph_r__": returned, "__eph_x__": source, "__eph_l__": iterated,
    "__eph_a__": put_attribute, "__eph_k__": put_item, "__eph_slice__": slice,
    **{f"__eph_{name}__": getattr(operator, name) for name in _IN_PLACE.values()},
}

# --------------------------------------------------------------------------
# Transformer
# --------------------------------------------------------------------------

_UNTOUCHED_CALLS = {
    "super", "locals", "globals", "vars", "dir", "eval", "exec", "isinstance", "issubclass", "hasattr",
    "getattr", "callable", "id", "iter", "property", "staticmethod", "classmethod",
    "breakpoint", "TypeVar", "NamedTuple", "TypedDict", "NewType",
    "__import__",  # callers look at the depth of its traceback
}
#: Methods of strings and containers, too frequent to be looked at when they have no argument.
_PLAIN_METHODS = {
    "strip", "lstrip", "rstrip", "lower", "upper", "title", "capitalize", "split", "splitlines", "isdigit", "isalpha",
    "encode", "decode", "items", "keys", "values", "copy", "clear", "pop", "popitem", "popleft", "reverse",
}
_DISPLAYS = (ast.Tuple, ast.List, ast.Set, ast.Dict, ast.Constant, ast.ListComp, ast.SetComp, ast.DictComp,
             ast.GeneratorExp, ast.JoinedStr)
#: What these return is always read by the interpreter itself.
_READ = {"__len__", "__length_hint__", "__hash__", "__index__", "__int__", "__float__", "__complex__", "__bytes__",
         "__fspath__", "__sizeof__"}


def _constant(n: ast.AST, *kinds: type) -> bool:
    return isinstance(n, ast.Constant) and (not kinds or type(n.value) in kinds)


class Transformer(ast.NodeTransformer):
    read = False  # inside __len__, __index__…
    inside: Any = None  # the function, or class, whose body this is
    me = ""  # the name of ``self``, in a class that derives from nothing

    def _call(self, name: str, args: list, at: ast.AST) -> ast.Call:
        fn = ast.copy_location(ast.Name(name, ast.Load()), at)
        return ast.copy_location(ast.Call(fn, args, []), at)

    # Annotations and patterns must stay literally as written.
    def visit_arg(self, node: ast.arg) -> ast.AST:
        return node

    def visit_AnnAssign(self, node: ast.AnnAssign) -> ast.AST:
        if node.value is not None:
            node.value = self.visit(node.value)
            if isinstance(self.inside, (ast.FunctionDef, ast.AsyncFunctionDef)) and self._handled(node.target):
                node.target = self.visit(node.target)
                return self._put(node.value, node.target)
        return node

    def _function(self, node: Any) -> ast.AST:
        returns, node.returns = node.returns, None
        params = getattr(node, "type_params", None)
        if params:
            node.type_params = []
        before = self.read, self.inside, self.me
        first = node.args.posonlyargs + node.args.args
        plain_class = isinstance(self.inside, ast.ClassDef) and not self.inside.bases and not self.inside.keywords
        self.read, self.inside, self.me = node.name in _READ, node, first[0].arg if first and plain_class else ""
        self.generic_visit(node)
        self.read, self.inside, self.me = before
        node.returns = returns
        if params:
            node.type_params = params
        return node

    visit_FunctionDef = visit_AsyncFunctionDef = _function

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
        before, self.inside = self.inside, node
        self.generic_visit(node)
        self.inside = before
        return node

    def _same(self, node: ast.AST) -> ast.AST:
        return node

    visit_MatchValue = visit_MatchMapping = visit_MatchClass = visit_TypeAlias = _same

    def visit_JoinedStr(self, node: ast.JoinedStr) -> ast.AST:
        if not any(isinstance(v, ast.FormattedValue) for v in node.values):
            return node
        return self._fstring(node)

    def _fstring(self, node: ast.JoinedStr) -> ast.AST:
        parts: list[ast.expr] = []
        for v in node.values:
            if isinstance(v, ast.FormattedValue):
                spec: ast.expr
                if v.format_spec is None:
                    spec = ast.Constant("")
                elif len(v.format_spec.values) == 1 and _constant(v.format_spec.values[0]):
                    spec = v.format_spec.values[0]
                else:
                    spec = self._fstring(v.format_spec)
                conv = ast.Constant(None if v.conversion == -1 else chr(v.conversion))
                part = ast.Tuple([self.visit(v.value), conv, spec], ast.Load())
                parts.append(ast.copy_location(part, v))
            else:
                parts.append(v)
        out = self._call("__eph_s__", parts, node)
        return ast.fix_missing_locations(out)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        f = node.func
        if not node.args and not node.keywords and isinstance(f, ast.Attribute) and f.attr in _PLAIN_METHODS:
            return node
        for k in node.keywords:  # sorted(…, key=str.lower): called from C
            if k.arg == "key" and not isinstance(k.value, (ast.Lambda, ast.Constant)):
                k.value = self._call("__eph_f__", [k.value], k.value)
        if isinstance(f, ast.Name) and f.id in ("map", "filter") and node.args \
                and not isinstance(node.args[0], (ast.Lambda, ast.Constant, ast.Starred)):
            node.args[0] = self._call("__eph_f__", [node.args[0]], node.args[0])
        if isinstance(f, ast.Name) and f.id in ("exec", "eval") and node.args \
                and not isinstance(node.args[0], ast.Starred):
            node.args[0] = self._call("__eph_x__", [node.args[0], ast.Constant(f.id)], node.args[0])
            ast.fix_missing_locations(node.args[0])
        if isinstance(f, ast.Name) and (f.id in _UNTOUCHED_CALLS or f.id.startswith("__eph_")):
            return node
        node.func = self._call("__eph_f__", [f], f)
        return node

    def _iterated(self, value: ast.expr) -> ast.expr:
        if isinstance(value, _DISPLAYS) or isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) \
                and value.func.attr in _PLAIN_METHODS and not value.args:
            return value
        return self._call("__eph_l__", [value], value)

    def visit_If(self, node: ast.If) -> ast.AST:
        # ``logging`` undoes the rounding of nanoseconds here.  A time in whole microseconds has none, and to
        # follow this question would cut every second in two.
        if isinstance(node.test, ast.BoolOp) and ast.unparse(node.test) == \
                "self.msecs == 999.0 and int(self.created) != ct // 1000000000":
            return ast.copy_location(ast.Pass(), node)
        self.generic_visit(node)
        return node

    def visit_For(self, node: ast.For) -> ast.AST:
        self.generic_visit(node)
        node.iter = self._iterated(node.iter)
        return node

    def visit_comprehension(self, node: ast.comprehension) -> ast.AST:
        self.generic_visit(node)
        if not node.is_async:
            node.iter = self._iterated(node.iter)
        return node

    def visit_YieldFrom(self, node: ast.YieldFrom) -> ast.AST:
        self.generic_visit(node)
        node.value = self._iterated(node.value)
        return node

    def visit_Starred(self, node: ast.Starred) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.ctx, ast.Load):
            node.value = self._iterated(node.value)
        return node

    # ``x.name = v`` and ``x[k] = v`` hand ``v`` over when ``x`` is a native object.

    def _handled(self, target: ast.AST) -> bool:
        """Whether something is to be done when storing there."""
        if isinstance(target, (ast.Tuple, ast.List)):
            return any(map(self._handled, target.elts))
        if isinstance(target, ast.Starred):
            return self._handled(target.value)
        if isinstance(target, ast.Attribute):
            private = target.attr.startswith("__") and not target.attr.endswith("__")
            return not private and not (isinstance(target.value, ast.Name) and target.value.id == self.me)
        return isinstance(target, ast.Subscript)

    def _key(self, s: ast.expr) -> ast.expr:
        if isinstance(s, ast.Slice):
            parts = [p if p is not None else ast.copy_location(ast.Constant(None), s) for p in (s.lower, s.upper, s.step)]
            return self._call("__eph_slice__", parts, s)
        if isinstance(s, ast.Tuple):
            s.elts = [self._key(x) for x in s.elts]
        return s

    def _put(self, value: ast.expr, target: Any) -> ast.stmt:
        if isinstance(target, ast.Attribute) and self._handled(target):
            call = self._call("__eph_a__", [value, target.value, ast.copy_location(ast.Constant(target.attr), target)], target)
        elif isinstance(target, ast.Subscript):
            call = self._call("__eph_k__", [value, target.value, self._key(target.slice)], target)
        else:
            return ast.copy_location(ast.Assign([target], value), target)
        return ast.copy_location(ast.Expr(call), target)

    def _unpacked(self, target: Any, later: list) -> Any:
        """The target with names of ours in it, to be stored in their turn."""
        if isinstance(target, (ast.Tuple, ast.List)):
            target.elts = [self._unpacked(t, later) for t in target.elts]
            return target
        if isinstance(target, ast.Starred):
            target.value = self._unpacked(target.value, later)
            return target
        name = f"__eph_{len(later)}"
        later.append(self._put(ast.copy_location(ast.Name(name, ast.Load()), target), target))
        return ast.copy_location(ast.Name(name, ast.Store()), target)

    def visit_Assign(self, node: ast.Assign) -> Any:
        self.generic_visit(node)
        if any(isinstance(t, (ast.Tuple, ast.List)) for t in node.targets) and len(node.targets) == 1:
            node.value = self._iterated(node.value)
        if isinstance(self.inside, (ast.FunctionDef, ast.AsyncFunctionDef)) and not isinstance(
                node.value, (ast.Constant, ast.Compare)) and any(map(self._handled, node.targets)):
            if len(node.targets) == 1 and not isinstance(node.targets[0], (ast.Tuple, ast.List)):
                return self._put(node.value, node.targets[0])
            later: list = []
            node.targets = [self._unpacked(t, later) for t in node.targets]
            return [node, *later]
        return node

    def visit_Subscript(self, node: ast.Subscript) -> ast.AST:
        self.generic_visit(node)
        s = node.slice
        if isinstance(s, ast.Slice):
            for part in ("lower", "upper", "step"):
                v = getattr(s, part)
                if v is not None and not self._literal(v):
                    setattr(s, part, self._call("__eph_i__", [v], v))
        elif not self._literal(s) and not isinstance(s, (ast.Tuple, ast.Starred)):
            node.slice = self._call("__eph_i__", [s], s)
        return node

    @staticmethod
    def _literal(n: ast.AST) -> bool:
        return isinstance(n, ast.Constant) or (isinstance(n, ast.UnaryOp) and isinstance(n.operand, ast.Constant))

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.op, ast.Mod) and not _constant(node.left, int, float):
            return self._call("__eph_m__", [node.left, node.right], node)
        if isinstance(node.op, ast.Div) and not _constant(node.right):
            node.right = self._call("__eph_p__", [node.right], node.right)
        return node

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        self.generic_visit(node)
        if len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            out: ast.expr = self._call("__eph_in__", [node.left, node.comparators[0]], node)
            if isinstance(node.ops[0], ast.NotIn):
                out = ast.copy_location(ast.UnaryOp(ast.Not(), out), node)
            return out
        return node

    def visit_AugAssign(self, node: ast.AugAssign) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.op, ast.Div) and not _constant(node.value):
            node.value = self._call("__eph_p__", [node.value], node.value)
        t = node.target
        if isinstance(t, ast.Name):
            if not isinstance(node.op, ast.Mod):
                return node
            cur: Any = ast.copy_location(ast.Name(t.id, ast.Load()), t)
            return ast.copy_location(ast.Assign([t], self._call("__eph_m__", [cur, node.value], node)), node)
        if not isinstance(self.inside, (ast.FunctionDef, ast.AsyncFunctionDef)) or _constant(node.value) \
                or not self._handled(t):
            return node

        def once(name: str, x: ast.expr) -> ast.expr:
            return ast.copy_location(ast.NamedExpr(ast.copy_location(ast.Name(name, ast.Store()), x), x), x)

        def again(name: str) -> ast.expr:
            return ast.copy_location(ast.Name(name, ast.Load()), t)
        cur = ast.Attribute(once("__eph_0", t.value), t.attr, ast.Load()) if isinstance(t, ast.Attribute) else \
            ast.Subscript(once("__eph_0", t.value), once("__eph_1", self._key(t.slice)), ast.Load())
        helper = "__eph_m__" if isinstance(node.op, ast.Mod) else f"__eph_{_IN_PLACE[type(node.op)]}__"
        new = self._call(helper, [ast.copy_location(cur, t), node.value], node)
        if isinstance(t, ast.Attribute):
            call = self._call("__eph_a__", [new, again("__eph_0"), ast.copy_location(ast.Constant(t.attr), t)], node)
        else:
            call = self._call("__eph_k__", [new, again("__eph_0"), again("__eph_1")], node)
        return ast.copy_location(ast.Expr(call), node)

    def _handed(self, value: ast.expr) -> ast.expr:
        if isinstance(value, (ast.Constant, ast.Compare)) or isinstance(value, ast.UnaryOp) \
                and isinstance(value.op, ast.Not):
            return value
        return self._call("__eph_i__" if self.read else "__eph_r__", [value], value)

    def visit_Return(self, node: ast.Return) -> ast.AST:
        self.generic_visit(node)
        if node.value is not None:
            node.value = self._handed(node.value)
        return node

    def visit_Yield(self, node: ast.Yield) -> ast.AST:
        self.generic_visit(node)
        if node.value is not None:
            node.value = self._handed(node.value)
        return node

    def visit_Lambda(self, node: ast.Lambda) -> ast.AST:
        before, self.read = self.read, False
        self.generic_visit(node)
        node.body = self._handed(node.body)
        self.read = before
        return node

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> ast.AST:
        before, self.read = self.read, False
        self.generic_visit(node)
        node.elt = self._handed(node.elt)
        self.read = before
        return node


def transform(tree: ast.Module) -> ast.Module:
    for node in ast.walk(tree):  # trees made by other tools may lack the ends
        if getattr(node, "lineno", None) is not None and getattr(node, "end_lineno", None) is None:
            node.end_lineno = node.lineno  # type: ignore[attr-defined]
            node.end_col_offset = node.col_offset  # type: ignore[attr-defined]
    return ast.fix_missing_locations(Transformer().visit(tree))


# --------------------------------------------------------------------------
# Which modules, and how
# --------------------------------------------------------------------------

_STDLIB_REWRITTEN = {
    "calendar", "email", "http", "json", "csv", "sched", "imaplib", "xmlrpc", "wsgiref",
    "gettext", "uuid", "plistlib", "zoneinfo", "unittest", "doctest", "urllib", "html", "string",
    "textwrap", "configparser", "mailbox", "ftplib", "smtplib", "shelve", "netrc", "cgi", "logging",
}
NEVER = {
    "doomsdate", "_pytest", "pytest", "pluggy", "py", "coverage", "xdist", "execnet", "numpy", "scipy",
    "pandas", "matplotlib", "sympy", "cffi", "pycparser", "setuptools", "pkg_resources", "pip",
    "_distutils_hack", "hypothesis", "iniconfig", "packaging", "pytest_timeout", "pytest_cov",
    "pytest_asyncio", "typing_extensions", "attr", "freezegun", "time_machine", "pytest_freezer", "greenlet", "gevent", "torch", "jax", "numba",
}


def wanted(fullname: str) -> bool:
    root = fullname.partition(".")[0]
    if root in sys.stdlib_module_names:
        return root in _STDLIB_REWRITTEN
    return root not in NEVER


def cache_dir() -> str | None:
    if os.environ.get("DOOMSDATE_NO_CACHE"):
        return None
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "doomsdate", f"{sys.implementation.cache_tag}-{VERSION}")


def compile_rewritten(source: bytes | str, path: str) -> types.CodeType:
    """Compile with the transformation; falls back to the original on failure."""
    file = _cache_file(source, path)
    code = _load(file)
    if code is None:
        try:
            code = _mark(compile(transform(ast.parse(source, path)), path, "exec", dont_inherit=True))
        except (RecursionError, ValueError, TypeError):
            return compile(source, path, "exec", dont_inherit=True)
        _store(file, code)
    return code


def _cache_file(source: bytes | str, path: str, kind: str = "") -> str | None:
    folder = cache_dir()
    if folder is None:
        return None
    data = source if isinstance(source, bytes) else source.encode("utf-8", "surrogatepass")
    return os.path.join(folder, hashlib.sha256(path.encode() + b"\0" + data).hexdigest()[:32] + kind)


def _read(path: str) -> bytes:
    """Like ``import`` does: programs that forbid reading files in an event loop let it through."""
    return machinery.SourceFileLoader("", path).get_data(path)


def _load(file: str | None) -> Any:
    try:
        return marshal.loads(_read(file))  # type: ignore[arg-type]
    except (OSError, ValueError, EOFError, TypeError):
        return None


def _store(file: str | None, x: Any) -> None:
    if file is None:
        return
    machinery.SourceFileLoader("", file).set_data(file, marshal.dumps(x))  # all at once, or not at all


_original_get_code = machinery.SourceFileLoader.get_code


def _get_code(self: Any, fullname: str) -> Any:
    if not wanted(fullname):
        return _original_get_code(self, fullname)
    path = self.get_filename(fullname)
    if not path.endswith(".py"):
        return _original_get_code(self, fullname)
    _done.add(fullname)
    return compile_rewritten(self.get_data(path), path)


def _untraced() -> dict[str, Callable]:
    """What the helpers come down to, without anything of ours: see ``install_helpers``."""
    same, letters = (lambda x, *_: x), {"r": repr, "s": str, "a": ascii}

    def text(*parts: Any, letters: dict = letters, tuple: type = tuple, format: Callable = format, type: type = type) -> str:
        return "".join([p if type(p) is not tuple else format(letters[p[1]](p[0]) if p[1] else p[0], p[2])
                        for p in parts])
    return {**HELPERS, **dict.fromkeys(("__eph_f__", "__eph_i__", "__eph_p__", "__eph_r__", "__eph_x__", "__eph_l__"), same),
            "__eph_m__": operator.mod, "__eph_in__": lambda x, box: x in box, "__eph_s__": text,
            "__eph_a__": lambda v, x, name, setattr=setattr: setattr(x, name, v),
            "__eph_k__": lambda v, x, key: operator.setitem(x, key, v)}


def install_helpers() -> None:
    if hasattr(builtins, "__eph_f__"):
        return
    for name, f in HELPERS.items():
        setattr(builtins, name, f)
    # When the interpreter ends, it puts back the ``builtins`` that it had at the beginning, then destroys the
    # last objects: their ``__del__`` may have been rewritten, and still needs helpers.
    for d in gc.get_objects():
        if type(d) is dict and d is not vars(builtins) and "__build_class__" in d and "ArithmeticError" in d:
            d.update(_untraced())
    atexit.register(forget)


@contextlib.contextmanager
def _aside() -> Iterator[None]:
    """Sources are read here, on our own account.  Tools that forbid blocking calls
    in an event loop would hold the program responsible for it."""
    events = sys.modules.get("asyncio.events")
    loop = events and events._get_running_loop()
    if loop is None:
        yield
        return
    events._set_running_loop(None)
    try:
        yield
    finally:
        events._set_running_loop(loop)


def install_import_hook() -> None:
    """Rewrite every module imported from now on."""
    install_helpers()
    machinery.SourceFileLoader.get_code = _get_code  # type: ignore[method-assign]


_forever = dict(_builtin_kind)


def forget(above: int = 0) -> None:
    """Drop what was remembered about the classes of the program: it must not keep them alive for ever."""
    if len(_builtin_kind) + len(_iteration) + len(_setters) + len(_instance_kind) + len(
            _function_kind) > above:
        for memory in (_builtin_kind, _iteration, _setters, _instance_kind, _function_kind, _native):
            memory.clear()
        _builtin_kind.update(_forever)


# --------------------------------------------------------------------------
# Rewriting functions that already exist
# --------------------------------------------------------------------------

_done: set[str] = set()


_MARK = "__eph__"  # last constant of every rewritten function


def marked(code: types.CodeType) -> bool:
    c = code.co_consts
    return bool(c) and type(c[-1]) is str and c[-1] == _MARK


def _mark(code: types.CodeType) -> types.CodeType:
    return code.replace(co_consts=(*[_mark(c) if isinstance(c, types.CodeType) else c for c in code.co_consts], _MARK))


def _identity(code: types.CodeType) -> tuple:
    """What tells a function from its neighbours, and from an edited version of itself.

    Notebooks compile each statement apart, which changes details of the
    bytecode; but the text of a cell never changes.
    """
    consts = [sorted(map(repr, c)) if isinstance(c, frozenset) else c
              for c in code.co_consts if not isinstance(c, types.CodeType)]
    body = repr((os.path.isfile(code.co_filename) and code.co_code, code.co_names, code.co_varnames, consts)).encode("utf-8", "surrogatepass")
    return code.co_name, code.co_firstlineno, code.co_freevars, zlib.crc32(body)


def _pair(old: types.CodeType, new: types.CodeType, out: dict, bodies: dict) -> None:
    """Match the functions of the original code with those of the rewritten one."""
    groups: dict = {}
    for side, code in enumerate((old, new)):
        for c in code.co_consts:
            if isinstance(c, types.CodeType):
                groups.setdefault((c.co_name, c.co_firstlineno, c.co_freevars), ([], []))[side].append(c)
    for a, b in groups.values():
        if len(a) == len(b):
            for x, y in zip(a, b):
                key = _identity(x)
                out[key] = y if bodies.setdefault(key, x.co_code) == x.co_code else None  # ``None``: which one?
                _pair(x, y, out, bodies)


_tables: dict[str, tuple[Any, dict]] = {}


def _table(path: str, globals_: dict) -> dict:
    """The functions found in a source file: what each is, and its rewritten form."""
    source = _text(path, globals_)
    if source is None:
        return {}
    known = _tables.get(path)
    if known is not None and known[0] == source:
        return known[1]
    file = _cache_file(source, path, ".functions")
    out = _load(file)
    if out is None:
        out = {}
        try:
            _pair(compile(source, path, "exec", dont_inherit=True), compile_rewritten(source, path), out, {})
        except (SyntaxError, ValueError, RecursionError):
            pass
        _store(file, out)
    _tables[path] = source, out
    return out


def _inner(v: Any) -> Iterator[Any]:
    """The functions behind a decorated one.  Never run code of the object itself:
    a module may hold proxies, which fail or act when their attributes are read."""
    for attribute in ("__func__", "__wrapped__", "fget", "func"):
        try:
            f = object.__getattribute__(v, attribute)
        except Exception:  # noqa: BLE001
            continue
        yield f


def _functions(ns: Any, module: str, seen: set) -> Any:
    for v in list(ns.values()):
        for f in (v, *_inner(v)):
            if type(f) is _FunctionType and id(f) not in seen:
                seen.add(id(f))
                yield f
        if issubclass(type(v), type) and v.__module__ == module and id(v) not in seen:
            seen.add(id(v))
            yield from _functions(vars(v), module, seen)


@_aside()
def instrument_module(module: types.ModuleType) -> bool:
    """Swap the bytecode of a loaded module's functions for a rewritten one."""
    name, path = module.__name__, getattr(module, "__file__", None)
    if name in _done:
        return True
    if not path or not path.endswith(".py"):
        return False
    install_helpers()
    table = _table(path, vars(module))
    for f in [*_functions(vars(module), name, set()), *_local_functions(path)]:
        if f.__code__.co_filename == path:
            swap_code(f, table)
    _done.add(name)  # last: other threads must not believe it too early
    for v in list(vars(module).values()):  # properties and operators run without being called
        if not issubclass(type(v), (type, _FunctionType, types.ModuleType)):  # ``isinstance`` would wake up a proxy
            for c in type(v).__mro__:
                follow(home(c))
    return True


_locals: dict[str, list] | None = None


def _local_functions(path: str) -> list:
    """The functions made by other functions of a file, which no name leads to."""
    global _locals
    if _locals is None:
        found: dict[str, list] = {}
        for f in gc.get_objects():
            if type(f) is _FunctionType and (f.__closure__ or "<locals>" in f.__qualname__) and not marked(f.__code__):
                found.setdefault(f.__code__.co_filename, []).append(weakref.ref(f))
        _locals = found
    return [f for f in (r() for r in _locals.pop(path, ())) if f is not None]


def swap_code(f: Any, table: dict) -> bool:
    code = f.__code__
    if marked(code):  # by another thread, a moment ago
        return True
    new = table.get(_identity(code))
    if new is not None:
        f.__code__ = new
    return new is not None


def _text(path: str, globals_: dict) -> bytes | str | None:
    if os.path.isfile(path):
        try:
            return _read(path)
        except OSError:
            return None
    return "".join(linecache.getlines(path, globals_)) or None  # typed in a notebook or at the prompt


@_aside()
def instrument_function(f: Any) -> bool:
    """Make ``f`` follow time, and its module with it.  ``False``: its source cannot be found."""
    while issubclass(type(f), functools.partial):
        f = f.func
    f = getattr(f, "__func__", f)
    if isinstance(f, type):
        for c in (*f.__mro__, type(f)):
            follow(home(c))
        return True
    if not isinstance(f, _FunctionType):
        f = getattr(type(f), "__call__", None)
        if not isinstance(f, _FunctionType):
            return True  # native code: it gets ordinary values
    if marked(f.__code__) or f.__code__.co_filename.startswith(PACKAGE_DIR):
        return True
    follow(f.__globals__.get("__name__"))
    if marked(f.__code__):
        return True
    install_helpers()  # f is a local function, or was decorated away
    return swap_code(f, _table(f.__code__.co_filename, f.__globals__))


__all__ = ["install_import_hook", "follow", "marked", "instrument_function", "instrument_module", "transform", "current",
           "EVERY", "LIN", "plain", "importlib"]
