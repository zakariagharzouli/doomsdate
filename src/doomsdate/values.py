"""Python values that remember how they depend on the clock.

Each object holds the concrete value the program would normally see, plus a
:class:`~.nodes.Node`.  Strings are real ``str``; numbers and dates only pass
for ``int``, ``float``, ``datetime``…, so that native code cannot read them
unnoticed (see :func:`_number`).
Operations compute the ordinary result and derive its node.  Comparisons and
truth tests return ordinary booleans and are reported to the current trace.
"""

from __future__ import annotations

import collections
import functools
import itertools
import math
import operator
import types
import re
import time as _time
from typing import Any, Callable

from _string import formatter_field_name_split as _split_field
from _string import formatter_parser as _parse_format

from .nodes import (
    DAY, EVERY, FAR, GRAIN, HOUR, LIN, MAX_DEPTH, MINUTE, SECOND, STEP, TICK, UP, UTC, WEEK,
    CalendarSource, ChangeSource, EPOCH_UTC, FoldSource, GridSource, Node, SignSource, TzSource, TzTransitions,
    TzWallSource,
    add_mono, beat_of, beside, lifted, merge, mono_of, neg, only_tz, rdate, rdatetime, rdelta, rtime, strip_tz, tz_fixed,
    union, wall,
)
from .trace import current

_time_strftime, _time_mktime, _time_asctime = _time.strftime, _time.mktime, _time.asctime
_struct_time = _time.struct_time
PYOP: dict[str, Callable] = {
    "<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
    "==": operator.eq, "!=": operator.ne,
}

# --------------------------------------------------------------------------
# Wrapping and unwrapping
# --------------------------------------------------------------------------


def node_of(x: Any, tr: Any = None) -> Node | None:
    """The live node of ``x`` in the current trace, or ``None``."""
    if type(x) in TRACKED:
        n = x._n
        if n is not None and n.trace is (tr or current()):
            return n
    return None


def plain(x: Any) -> Any:
    """The ordinary object equal to ``x``, free of any tracking."""
    t = type(x)
    if t not in TRACKED:
        return x
    return t._plain(x)


def operand(x: Any, tr: Any) -> Any:
    """``x`` as an argument of a node: its node if live, else a plain value."""
    if type(x) in TRACKED:
        n = x._n
        if n is not None and n.trace is tr:
            return n
        return type(x)._plain(x)
    return x


def wrap(v: Any, n: Node) -> Any:
    """Attach ``n`` to the concrete result ``v``."""
    if n.kind == LIN and n.slope == 0 and not n.src or n.kind == STEP and not n.src:
        return v  # does not depend on the launch instant after all
    if v is True or v is False:
        n.trace.observe("bool", n, None, v)
        return v
    cls = WRAPPERS.get(type(v))
    if cls is None:
        if type(v) is tuple:
            return tuple(wrap(x, lifted(operator.getitem, (n, i), "[]")) for i, x in enumerate(v))
        n.trace.observe("pin", n, None, v)
        return v
    if n.depth > MAX_DEPTH:
        n.trace.observe("pin", n, None, v, "expression too deep")
        return v
    return cls._make(v, n)


def pin(x: Any, cause: str = "") -> Any:
    """Report that opaque code sees ``x``; return the plain value."""
    if type(x) not in TRACKED:
        return x
    v = type(x)._plain(x)
    n = x._n
    if n is not None and n.trace is current():
        n.trace.observe("pin", n, None, v, cause)
    return v


def attempt(f: Callable, ops: Any, op: str, tr: Any, src: tuple | None = None) -> Any:
    """Concrete result of ``f``; a failure is an observation like any other."""
    try:
        return f(*[a.ev(0) if isinstance(a, Node) else a for a in ops])
    except Exception as e:
        if tr is not None and any(isinstance(a, Node) for a in ops):
            n = lifted(f, ops, op) if src is None else Node(f, ops, STEP, src, op=op)
            tr.observe("raises", n, type(e), True)
        raise


def lift(f: Callable, *args: Any, op: str = "", mono: Any = None, layout: Any = None,
         may_raise: bool = False) -> Any:
    """Apply a pure function; the result changes only when its inputs do."""
    tr = current()
    ops = [operand(a, tr) for a in args]
    op = op or getattr(f, "__name__", "f")
    v = attempt(f, ops, op, tr)
    if tr is None or not any(isinstance(a, Node) for a in ops):
        return v
    n = lifted(f, ops, op, layout, mono)
    if may_raise:
        tr.observe("ok", n, None, True)
    return wrap(v, n)


# --------------------------------------------------------------------------
# What native code may see
# --------------------------------------------------------------------------

#: Types whose instances hold nothing of ours.
ATOMS = frozenset({int, str, float, bool, bytes, type(None), complex, types.FunctionType, types.ModuleType})
_LAZY = (map, filter, zip, enumerate, reversed, type(iter([])), type(iter(())), type(iter({})), type(iter(set())),
         *(t for t in vars(itertools).values() if isinstance(t, type)))
_VIEWS = (type({}.keys()), type({}.values()), type({}.items()))
MANY = 200_000


class _TooMany(Exception):
    pass


def ordinary(x: Any) -> Any:
    """``x`` for native code: whatever is tracked in it is pinned and made ordinary.

    Mutable containers are updated in place: what was pinned cannot change
    within the certificate, so an ordinary value says as much.
    """
    if type(x) in ATOMS:
        return x
    tr = current()
    if tr is None or not tr.reads:  # nothing tracked can exist yet
        return plain(x)
    if issubclass(type(x), _LAZY):  # not ``isinstance``, which would ask a proxy what it stands for
        return map(ordinary, x) if type(x) is not map else (ordinary(y) for y in x)
    left = [MANY]
    try:
        return _ordinary(x, {}, left)
    except (_TooMany, RecursionError):
        tr.bucket.incomplete = "native code receives more data than can be checked"
        return x


def _attributes(x: Any) -> list[tuple[str, Any]]:
    out = []
    try:
        d = object.__getattribute__(x, "__dict__")
        if type(d) is dict and not issubclass(type(x), (type, types.ModuleType)):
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


def _set(x: Any, name: str, value: Any) -> None:
    try:
        object.__setattr__(x, name, value)
    except (AttributeError, TypeError):
        pass


DEEP = 3  # how far native code is supposed to look into objects, from attribute to attribute


def emptied(xs: Any) -> None:
    """The same for what the attributes of ``xs`` hold: an extension may read them (``orjson.dumps(record)``)."""
    tr, left, seen = current(), [20_000], {}
    try:
        for x in xs:
            if type(x) not in ATOMS:
                _ordinary(x, seen, left, DEEP)
    except (_TooMany, RecursionError):
        tr.bucket.incomplete = "an extension module receives more data than can be checked"


def _ordinary(x: Any, seen: dict, left: list, deep: int = 0) -> Any:
    t = type(x)
    if t in ATOMS:
        return x
    if t in TRACKED:
        return pin(x, "passed to native code")
    if not issubclass(t, _CONTAINERS):
        if deep and id(x) not in seen and not issubclass(t, type):
            seen[id(x)] = x
            held = _attributes(x)
            left[0] -= len(held)
            if left[0] < 0:
                raise _TooMany
            for name, y in held:
                if type(y) not in ATOMS and (z := _ordinary(y, seen, left, deep - 1)) is not y:
                    _set(x, name, z)
        return x
    if id(x) in seen:
        return seen[id(x)]
    seen[id(x)] = x
    left[0] -= len(x)
    if left[0] < 0:
        raise _TooMany
    if issubclass(t, dict):
        rename = False
        for k, y in dict.items(x):
            if type(y) not in ATOMS and (z := _ordinary(y, seen, left, deep)) is not y:
                dict.__setitem__(x, k, z)  # same key: allowed while iterating
            rename = rename or type(k) not in ATOMS and _ordinary(k, seen, left, deep) is not k
        if rename:
            items = [(_ordinary(k, seen, left, deep), y) for k, y in dict.items(x)]
            dict.clear(x)
            dict.update(x, items)
        return x
    new = [y if type(y) in ATOMS else _ordinary(y, seen, left, deep) for y in x]
    if all(a is b for a, b in zip(new, x)):
        return x
    if issubclass(t, (list, collections.deque)):
        for i, y in enumerate(new):
            x[i] = y
        return x
    if issubclass(t, set):
        set.clear(x)
        set.update(x, new)
        return x
    seen[id(x)] = out = (remade(x, new) if issubclass(t, tuple) else
                         frozenset(new) if issubclass(t, frozenset) else new)
    return out


def remade(x: tuple, items: list) -> tuple:
    """The same tuple with other elements."""
    if type(x) is TStruct:
        return _struct_time(items, {k: plain(getattr(x, k)) for k in ("tm_zone", "tm_gmtoff")})
    out = tuple.__new__(type(x), items)
    if getattr(x, "__dict__", None):
        out.__dict__.update(x.__dict__)
    return out


_CONTAINERS = (list, tuple, dict, set, frozenset, collections.deque, *_VIEWS)

# --------------------------------------------------------------------------
# Comparisons, shared by every class
# --------------------------------------------------------------------------

_FAMILY = {int: "n", float: "n", bool: "n", str: "s", rdatetime: "dt", rdate: "d",
           rdelta: "td", rtime: "t"}
_REFLECTED = {"<": "__gt__", ">": "__lt__", "<=": "__ge__", ">=": "__le__", "==": "__eq__", "!=": "__ne__"}
_native: dict[tuple[type, str], bool] = {}


def reads(t: type, operator_name: str) -> bool:
    """Whether this operator of ``t`` is native code that could understand our
    operand: ``Decimal`` and ``complex`` do, lists and Python classes do not."""
    key = (t, operator_name)
    found = _native.get(key)
    if found is None:
        owner = next((c for c in t.__mro__ if operator_name in c.__dict__), object)
        found = _native[key] = not (
            owner is object or owner.__module__ == "builtins" and owner is not complex
            or isinstance(owner.__dict__[operator_name], types.FunctionType))
    return found


def compare(op: str, a: Any, b: Any) -> Any:
    """``a op b`` where ``a`` is one of ours."""
    tr = current()
    tb = type(b)
    pa = type(a)._plain(a)
    if tb in TRACKED:
        pb = tb._plain(b)
    else:
        pb = b
        if tb not in _FAMILY:
            if b is None:
                return NotImplemented
            if isinstance(b, (rdatetime, rdate, rdelta, rtime, int, float, str)):
                pass  # subclass of a known scalar: comparable as it stands
            elif reads(tb, _REFLECTED[op]):
                return PYOP[op](pin(a, "compared by native code"), b)
            else:
                return NotImplemented
    v = PYOP[op](pa, pb)
    if tr is None:
        return v
    na, nb = operand(a, tr), operand(b, tr)
    if not isinstance(na, Node) and not isinstance(nb, Node):
        return v
    if op in ("==", "!="):
        fa, fb = _FAMILY.get(type(pa)), _FAMILY.get(type(pb))
        if fa and fb and fa != fb:
            return v
        if fa == fb and fa in ("dt", "t") and (pa.tzinfo is None) != (pb.tzinfo is None):
            return v
        if fa == fb == "dt" and pa.tzinfo is not pb.tzinfo:
            na, nb = _pep495(na), _pep495(nb)
    tr.observe(op, na, nb, v)
    return v


def _pep495(n: Any) -> Any:
    """``==`` between two zones is always false while a local hour is repeated or
    skipped, even for the same instant: such comparisons must see these hours."""
    if not isinstance(n, Node) or n.kind == STEP or tz_fixed(tz := n.ev(0).tzinfo):
        return n
    return Node(_identity, (n,), LIN, (*n.src, TzSource(n, tz), TzWallSource(wall(n), tz)), n.slope, None, "id")


def _compare_methods(ns: dict, base: type) -> None:
    for name, op in (("__lt__", "<"), ("__le__", "<="), ("__gt__", ">"), ("__ge__", ">="),
                     ("__eq__", "=="), ("__ne__", "!=")):
        def method(self: Any, other: Any, _op: str = op, _raw: Callable = getattr(base, name)) -> Any:
            if self._n is None and (type(other) not in TRACKED or other._n is None):
                return _raw(self, other) if base is str else PYOP[_op](self._v, plain(other))
            return compare(_op, self, other)
        method.__name__ = name
        ns[name] = method


def _missing(label: str) -> Callable:
    def getattribute(self: Any, name: str) -> Any:
        if name == "_n":  # instance made by C code that bypasses our constructor
            return None
        raise AttributeError(f"'{label}' object has no attribute '{name}'", name=name, obj=self)
    return getattribute


def _hash(self: Any) -> int:
    return hash(pin(self, "used as a dictionary key or set member"))


# --------------------------------------------------------------------------
# Numbers
# --------------------------------------------------------------------------

_NUMERIC = (int, float)


def is_number(x: Any) -> bool:
    return isinstance(x, _NUMERIC)


def arith(sym: str, f: Callable, a: Any, b: Any) -> Any:
    """``a sym b`` on numbers, at least one of them tracked."""
    tr = current()
    if tr is None:
        return f(plain(a), plain(b))
    na, nb = operand(a, tr), operand(b, tr)
    v = attempt(f, (na, nb), sym, tr)
    ta, tb = isinstance(na, Node), isinstance(nb, Node)
    if not ta and not tb:
        return v
    if type(v) is int:  # nothing added: still the very same field of a date
        if type(nb) is int and nb == 0 and sym in ("+", "-"):
            return a
        if type(na) is int and na == 0 and sym == "+":
            return b
    return wrap(v, arith_node(sym, f, na, nb, ta, tb))


def _sum_mono(na: Any, nb: Any, mb: Any) -> Any:
    """Monotony of ``na + nb``, where ``mb`` is that of ``nb``."""
    ma = mono_of(na)
    best = add_mono(ma, mb)
    if best is None:  # they pull in opposite ways: split where a staircase steps
        for m in (add_mono(ma, (0, nb.src)) if nb.kind == STEP else None,
                  add_mono((0, na.src), mb) if na.kind == STEP else None):
            if m and EVERY not in m[1] and (best is None or _grain(m[1]) > _grain(best[1])):
                best = m
    return best


def _product_mono(na: Any, nb: Any) -> Any:
    """Monotony of the product of two staircases: one of them only gives the sign."""
    best = None
    for x, y in ((na, nb), (nb, na)):
        m = mono_of(x)
        if m and m[0] and EVERY not in y.src:
            r = merge(m[1], y.src)
            if best is None or _grain(r) > _grain(best[1]):
                best = (2, r)
    return best


def stepped(f: Callable, args: tuple, op: str, mono: Any) -> Node:
    """A staircase built on another: when it is much longer, its own steps are its breaks."""
    n = lifted(f, args, op, mono=mono)
    g = n.grain
    if not mono or not mono[0] or g >= HOUR or EVERY in n.src:
        return n
    try:
        rise = abs(n.ev(64 * g) - n.ev(0))
    except Exception:  # noqa: BLE001
        return n
    if rise > 16:
        return n
    out = lifted(f, args, op, mono=mono)
    out.src = (*mono[1], ChangeSource(n, int(64 * g // max(1, rise))))
    return out


def _grain(src: tuple) -> int:
    return min((q.grain for q in src), default=FAR)


def arith_node(sym: str, f: Callable, na: Any, nb: Any, ta: bool, tb: bool) -> Node:
    ka = na.kind if ta else STEP
    kb = nb.kind if tb else STEP
    kind = max(ka, kb)
    args = (na, nb)
    if sym in ("+", "-"):
        mono = _sum_mono(na, nb, mono_of(nb) if sym == "+" else neg(mono_of(nb)))
        if kind == STEP:
            n = lifted(f, args, sym, mono=mono)
            n.tail = min(na.tail if ta else DAY, nb.tail if tb else DAY)
            return n
        sa = na.slope if ka == LIN else 0
        sb = nb.slope if kb == LIN else 0
        slope = None if sa is None or sb is None else (sa + sb if sym == "+" else sa - sb)
        return Node(f, args, LIN, union(args), slope, mono, sym)
    if sym in ("*", "/"):
        if kind == STEP:
            mono = None
            if ta and not tb and nb:
                mono = mono_of(na) if nb > 0 else neg(mono_of(na))
            elif sym == "*" and tb and not ta and na:
                mono = mono_of(nb) if na > 0 else neg(mono_of(nb))
            elif sym == "*" and ta and tb:
                mono = _product_mono(na, nb)
            return _maybe_zero(sym, lifted(f, args, sym, mono=mono), tb)
        if ta and not tb:
            if not nb:
                return lifted(f, args, sym)
            slope = None if na.slope is None else (na.slope * nb if sym == "*" else na.slope / nb)
            return Node(f, args, LIN, na.src, slope, mono_of(na) if nb > 0 else neg(mono_of(na)), sym)
        if tb and not ta and sym == "*":
            if not na:
                return lifted(f, args, sym)
            slope = None if nb.slope is None else na * nb.slope
            return Node(f, args, LIN, nb.src, slope, mono_of(nb) if na > 0 else neg(mono_of(nb)), sym)
        if ta and tb and (kb == STEP or sym == "*" and ka == STEP):
            return _maybe_zero(sym, Node(f, args, LIN, union(args), None, None, sym), tb)
        return _maybe_zero(sym, lifted(f, args, sym), tb)
    if sym in ("//", "%") and ta and not tb and nb and ka == LIN:
        grid = GridSource(na, abs(nb))
        src = (*na.src, grid)
        mono = mono_of(na) if nb > 0 else neg(mono_of(na))
        if sym == "//":
            n = Node(f, args, STEP, src, None, mono, sym)
            grid.owner = n
            return n
        grid.owner = Node(operator.floordiv, args, STEP, src, None, mono, "//")
        return Node(f, args, LIN, src, na.slope, None, sym)
    if sym in ("//", "%") and ta and not tb and nb and na.mono and na.mono[0]:
        floor = stepped(operator.floordiv, args, "//", na.mono if nb > 0 else neg(na.mono))
        if sym == "//":
            return floor
        return lifted(f, args, sym, mono=(na.mono[0], merge(na.mono[1], (ChangeSource(floor, floor.grain),))))
    return _maybe_zero(sym, lifted(f, args, sym), tb and sym in ("//", "%"))


def _maybe_zero(sym: str, n: Node, tracked_divisor: bool) -> Node:
    if tracked_divisor and sym in ("/", "//", "%"):
        n.trace.observe("ok", n, None, True)
    return n


def to_grid(f: Callable, x: Any, unit: Any = 1, offset: Any = 0, op: str = "", extra: tuple = (),
            ordered: bool = True) -> Any:
    """floor/ceil/int/round of a number: a staircase on an affine value."""
    v = f(plain(x), *extra)
    tr = current()
    n = operand(x, tr)
    if tr is None or not isinstance(n, Node):
        return v
    if n.kind == STEP:
        return wrap(v, stepped(f, (n, *extra), op, mono_of(n) if ordered else None))
    grid = GridSource(n, unit, offset)
    grid.owner = out = Node(f, (n, *extra), STEP, (*n.src, grid), None, mono_of(n) if ordered else None, op)
    return wrap(v, out)


def to_int(x: Any = 0, /, *args: Any, **named: Any) -> Any:
    base = (*args, *named.values())
    if len(base) > 1 or named and "base" not in named:
        return int(plain(x), *args, **named)  # let CPython raise
    if base or isinstance(x, str):
        return lift(int, x, *base, op="int", may_raise=True)
    if type(x) is TInt:
        return x
    return to_grid(int, x, op="int") if is_number(x) else int(x)


def to_float(x: Any = 0.0) -> Any:
    t = type(x)
    if t is TFloat:
        return x
    if t is TInt:
        tr = current()
        n = operand(x, tr)
        if isinstance(n, Node) and n.kind == LIN:
            return wrap(float(plain(x)), Node(float, (n,), LIN, n.src, n.slope, mono_of(n), "float"))
        return lift(float, x, op="float", mono=mono_of(n))
    if t is TStr:
        return lift(float, x, op="float", may_raise=True)
    return float(x)


def to_round(number: Any, ndigits: Any = None) -> Any:
    x_, nd = number, plain(ndigits)
    if not is_number(x_):
        return round(x_) if nd is None else round(x_, nd)
    unit = 1 if not nd else 10.0 ** -nd
    extra = () if nd is None else (nd,)
    return to_grid(round, x_, unit, unit / 2, "round", extra)


def to_abs(x: Any) -> Any:
    v = abs(plain(x))
    tr = current()
    n = operand(x, tr)
    if tr is None or not isinstance(n, Node):
        return v
    m, sign = mono_of(n), SignSource(n)
    mono = (2, merge(m[1], (sign,))) if m and m[0] in (1, -1) else None
    if n.bounds and n.bounds[0] >= 0:
        return x
    if n.kind == STEP or n.slope is None:
        return wrap(v, lifted(abs, (n,), "abs", mono=mono))
    return wrap(v, Node(abs, (n,), LIN, (*n.src, sign), None, mono, "abs"))


def to_sign(x: Any, y: Any) -> Any:
    """``math.copysign(1, y)`` only depends on the sign of ``y``."""
    v = math.copysign(plain(x), plain(y))
    tr = current()
    n = operand(y, tr)
    m = mono_of(n)
    if tr is None or not isinstance(n, Node) or type(x) in TRACKED or not m or not m[0] or x < 0:
        return lift(math.copysign, x, y, op="copysign")
    return wrap(v, Node(math.copysign, (x, n), STEP, (*m[1], SignSource(n)), None, m, "copysign"))


def _number_methods(ns: dict, base: type) -> None:
    ops = {"add": ("+", operator.add), "sub": ("-", operator.sub), "mul": ("*", operator.mul),
           "truediv": ("/", operator.truediv), "floordiv": ("//", operator.floordiv),
           "mod": ("%", operator.mod), "pow": ("**", operator.pow)}
    if base is int:
        ops.update({"and": ("&", operator.and_), "or": ("|", operator.or_),
                    "xor": ("^", operator.xor), "lshift": ("<<", operator.lshift),
                    "rshift": (">>", operator.rshift)})
    for name, (sym, f) in ops.items():
        def fwd(self: Any, other: Any, *m: Any, _s: str = sym, _f: Callable = f, _r: str = f"__r{name}__") -> Any:
            if m:
                return pow(pin(self), pin(other), pin(m[0]))
            if is_number(other):
                return arith(_s, _f, self, other)
            return _with(_f, _r, self, other, False)

        def rev(self: Any, other: Any, *m: Any, _s: str = sym, _f: Callable = f, _r: str = f"__{name}__") -> Any:
            if m:
                return pow(pin(other), pin(self), pin(m[0]))
            if is_number(other):
                return arith(_s, _f, other, self)
            return _with(_f, _r, self, other, True)
        ns[f"__{name}__"], ns[f"__r{name}__"] = fwd, rev
    ns["__divmod__"] = lambda self, o: (self // o, self % o) if is_number(o) else NotImplemented
    ns["__rdivmod__"] = lambda self, o: (o // self, o % self) if is_number(o) else NotImplemented
    ns["__neg__"] = lambda self: arith("*", operator.mul, self, -1)
    ns["__pos__"] = lambda self: self
    ns["__abs__"] = to_abs
    ns["__bool__"] = _truth
    ns["__round__"] = to_round
    ns["__floor__"] = lambda self: to_grid(math.floor, self, op="floor")
    ns["__ceil__"] = lambda self: to_grid(math.ceil, self, op="ceil")
    ns["__trunc__"] = lambda self: to_grid(int, self, op="int")
    ns["__int__"] = lambda self: pin(to_int(self))
    ns["__float__"] = lambda self: pin(to_float(self))
    ns["__complex__"] = lambda self: complex(pin(self))
    ns["__array_ufunc__"] = None  # numpy leaves the operation to us
    if base is int:
        ns["__index__"] = lambda self: pin(self)
        ns["__invert__"] = lambda self: arith("-", operator.sub, -self, 1)


def _with(f: Callable, theirs: str, x: Any, other: Any, swapped: bool) -> Any:
    """Arithmetic with something that is not a number; ``theirs`` is its operator."""
    t = type(other)
    if t is str and f is operator.mul:
        return lift(f, other, x, op="*")
    if t in WRAPPERS and t is not str:  # a genuine timedelta, made before the clock was patched
        other = WRAPPERS[t]._make(other, None)
    elif reads(t, theirs):
        x = pin(x, "used by native arithmetic")
    else:
        return NotImplemented
    return f(other, x) if swapped else f(x, other)


def _truth(self: Any) -> bool:
    v = bool(plain(self))
    n = node_of(self)
    if n is not None:
        n.trace.observe("bool", n, None, v)
    return v


# --------------------------------------------------------------------------
# Strings
# --------------------------------------------------------------------------

Layout = list  # [(start, end, sources)] covering a prefix of the string


def concat(parts: list) -> Any:
    """Concatenation of strings, some of them tracked."""
    tr = current()
    ops = [operand(p, tr) for p in parts]
    vals = [o.ev(0) if isinstance(o, Node) else o for o in ops]
    v = "".join(vals)
    if tr is None or not any(isinstance(o, Node) for o in ops):
        return v
    layout, pos = [], 0
    for o, x in zip(ops, vals):
        if isinstance(o, Node):
            if o.layout is None or o.layout[-1][1] != len(x):
                layout = [*layout, *_moved(o.layout, pos)] if o.layout else layout
                break
            layout += _moved(o.layout, pos)
        elif x:
            layout.append((pos, pos + len(x), ()))
        pos += len(x)
    return wrap(v, lifted(_join, ops, "concat", layout or None))


def _join(*parts: str) -> str:
    return "".join(parts)


def _moved(layout: Layout, d: int) -> Layout:
    return [(a + d, b + d, q) for a, b, q in layout]


def _slice(s: Any, i: int, j: int, full: slice | int) -> Any:
    """Characters ``[i, j)`` of a string whose layout is known there."""
    n = node_of(s)
    v = plain(s)[full]
    if n is None:
        return v
    if n.layout and i >= 0 and n.layout[-1][1] >= j:
        src, sub = [], []
        for a, b, q in n.layout:
            if a < j and b > i:
                src += [x for x in q if x not in src]
                sub.append((max(a, i) - i, min(b, j) - i, q))
        out = Node(operator.getitem, (n, full), STEP, tuple(src), op="[]", layout=sub)
        return wrap(v, out)
    return wrap(v, lifted(operator.getitem, (n, full), "[]"))


def format_value(x: Any, spec: Any = "", /) -> Any:
    """``format(x, spec)`` keeping track of time dependence."""
    spec = pin(spec)
    t = type(x)
    if t in ATOMS:
        return format(x, spec)
    if t not in TRACKED:
        if _in_python(t, "__format__") or not spec and t.__format__ is object.__format__ and _in_python(t, "__str__"):
            return format(x, spec)
        return consume(format, x, spec)
    if node_of(x) is None:
        return format(plain(x), spec)
    if isinstance(x, (rdatetime, rdate, rtime)):
        return x.strftime(spec) if spec else to_str(x)
    if t is TFloat and x._n.kind == LIN:
        m = re.fullmatch(r"[^.%]*\.(\d+)f", spec)
        if m:
            unit = 10.0 ** -int(m[1])
            return to_grid(format, x, unit, unit / 2, "format", (spec,), ordered=False)
    return lift(format, x, spec, op="format")


DOORS: set[int] = set()  # identities: comparing code objects is slow, and equal ones may differ in origin


def door(f: Callable) -> Callable:
    """Mark a function that runs native code: what Python functions called from
    there return is read by native code (see :func:`rewrite.returned`)."""
    DOORS.add(id(f.__code__))  # type: ignore[attr-defined]
    return f


@door
def consume(f: Callable, *args: Any) -> Any:
    return f(*args)


def _in_python(t: type, method: str) -> bool:
    """Whether ``str(x)`` hands over, untouched, what a Python method returned."""
    f = getattr(t, method)
    return isinstance(f, types.FunctionType) or (
        method == "__str__" and f is object.__str__ and isinstance(t.__repr__, types.FunctionType))


def to_str(*args: Any, **named: Any) -> Any:
    if len(args) != 1 or named:
        return str(*map(pin, args), **named)
    x = args[0]
    t = type(x)
    if t in ATOMS:
        return str(x)
    if t not in TRACKED:
        return str(x) if _in_python(t, "__str__") else consume(str, x)
    if x._n is None:
        return str(plain(x))
    if t is TStr:
        return x
    if t is TDateTime:
        return x.isoformat(" ")
    if t is TDate:
        return x.isoformat()
    return lift(str, x, op="str")


def to_repr(x: Any) -> Any:
    t = type(x)
    if t not in TRACKED:
        return repr(x) if t in ATOMS or _in_python(t, "__repr__") else consume(repr, x)
    if node_of(x) is None:
        return repr(plain(x))
    return lift(repr, x, op="repr")


def fstring(*parts: Any) -> Any:
    """Runtime of a rewritten f-string: constants or (value, conversion, spec)."""
    out = []
    for p in parts:
        if type(p) is tuple:
            x, conv, spec = p
            if conv == "r":
                x = to_repr(x)
            elif conv == "s":
                x = to_str(x)
            elif conv == "a":
                x = lift(ascii, x) if type(x) in TRACKED else consume(ascii, x)
            p = format_value(x, spec)
        out.append(p)
    return concat(out)


_PERCENT = re.compile(r"%(?:\((?P<key>[^)]*)\))?(?P<flags>[-#0 +]*)(?P<width>\*|\d*)"
                      r"(?:\.(?P<prec>\*|\d*))?[hlL]?(?P<conv>.)", re.S)


@door
def percent(fmt: Any, args: Any) -> Any:
    """``fmt % args`` for a string format."""
    tr = current()
    many = args if type(args) is tuple else (args,)
    mapping = args if type(args) is not tuple and not isinstance(args, str) and hasattr(args, "__getitem__") else None
    values = list(args.values()) if isinstance(args, dict) else many
    if type(fmt) not in TRACKED and all(type(a) in ATOMS for a in values):
        return fmt % args
    if tr is None:
        return plain(fmt) % ordinary(args)
    if node_of(fmt, tr) is not None:
        return lift(operator.mod, fmt, ordinary(args), op="%")
    fmt = plain(fmt)
    parts, pos, i = [], 0, 0
    try:
        for m in _PERCENT.finditer(fmt):
            if m.start() > pos:
                parts.append(fmt[pos:m.start()])
            pos = m.end()
            conv = m["conv"]
            if conv == "%":
                parts.append("%")
                continue
            if "*" in (m["width"], m["prec"]):
                raise LookupError
            if m["key"] is not None:
                x = mapping[m["key"]]
            else:
                x, i = many[i], i + 1
            one = "%" + m[0][m[0].index(")") + 1:] if m["key"] is not None else m[0]
            if type(x) not in TRACKED:
                if conv not in "sr" or type(x) in ATOMS:
                    parts.append(one % (x,))
                    continue
                x = to_str(x) if conv == "s" else to_repr(x)
                one = one[:-1] + "s"
            if conv in "di" and type(x) is TFloat:
                x = to_int(x)
            if conv in "fF" and node_of(x) is not None and x._n.kind == LIN:
                unit = 10.0 ** -int(m["prec"] or 6)
                parts.append(to_grid(lambda y, o=one: o % (y,), x, unit, unit / 2, "%", ordered=False))
                continue
            if conv == "s":
                x = to_str(x)
            parts.append(lift(_percent, one, x, op="%"))
        if i < len(many) and mapping is None:
            raise TypeError
        if pos < len(fmt):
            parts.append(fmt[pos:])
        return concat(parts)
    except (LookupError, TypeError, ValueError):
        return fmt % ordinary(args)


def _percent(fmt: str, x: Any) -> str:
    return fmt % (x,)


_percent1 = _percent


def str_format(fmt: Any, /, *args: Any, **kwargs: Any) -> Any:
    return format_map(fmt, kwargs, args)


def format_map(fmt: Any, kwargs: Any, args: tuple = ()) -> Any:
    """``fmt.format(...)`` rebuilt on :func:`format_value`."""
    fmt = pin(fmt)
    counter = [0]

    def build(f: str) -> Any:
        parts = []
        for lit, field, spec, conv in _parse_format(f):
            if lit:
                parts.append(lit)
            if field is None:
                continue
            first, rest = _split_field(field)
            if first == "":
                first, counter[0] = counter[0], counter[0] + 1
            x = args[first] if isinstance(first, int) else kwargs[first]
            for is_attr, key in rest:
                x = getattr(x, key) if is_attr else x[key]
            parts.append((x, conv, build(spec) if spec and "{" in spec else spec or ""))
        return fstring(*parts)

    return build(fmt)


def _getitem(self: Any, i: Any) -> Any:
    n = node_of(self)
    if n is None:
        return str.__getitem__(self, i)
    if isinstance(i, slice):
        i = slice(pin(i.start), pin(i.stop), pin(i.step))
        a, b, st = i.start or 0, i.stop, i.step
        if st in (None, 1) and a >= 0 and b is not None and b >= 0:
            return _slice(self, a, b, i)
        if st in (None, 1) and a >= 0 and b is None and n.layout and _whole(n):
            return _slice(self, a, n.layout[-1][1], i)
        return lift(operator.getitem, self, i, op="[]")
    i = pin(i)
    if i >= 0:
        return _slice(self, i, i + 1, i)
    return lift(operator.getitem, self, i, op="[]", may_raise=True)


def _whole(n: Node) -> bool:
    return n.layout[-1][1] == len(n.ev(0)) and all(q is not EVERY for _, _, qs in n.layout for q in qs)


def _split(self: Any, sep: Any = None, maxsplit: Any = -1, _name: str = "split") -> Any:
    n = node_of(self)
    sep, maxsplit = pin(sep), pin(maxsplit)
    v = getattr(plain(self), _name)(sep, maxsplit)
    if n is None:
        return v
    if _name == "split" and sep and n.layout:
        out, pos = [], 0
        for part in v:
            end = pos + len(part)
            if n.layout[-1][1] < end:
                break
            # The separator must sit in a constant region of the layout.
            if any(a < end + len(sep) and b > end and q for a, b, q in n.layout) and part is not v[-1]:
                break
            out.append(_slice(self, pos, end, slice(pos, end)))
            pos = end + len(sep)
        if len(out) == len(v) and _whole(n):
            return out
    pieces = lifted(lambda s: tuple(getattr(s, _name)(sep, maxsplit)), (n,), "." + _name)
    # The program will at least see how many pieces there are.
    n.trace.observe("pin", lifted(len, (pieces,), "len"), None, len(v), "number of pieces")
    return [wrap(x, lifted(operator.getitem, (pieces, i), "[]")) for i, x in enumerate(v)]


def _string_methods(ns: dict) -> None:
    skip = {"encode", "split", "rsplit", "format", "format_map", "join", "maketrans"}
    for name in dir(str):
        if name.startswith("_") or name in skip:
            continue
        def method(self: Any, *args: Any, _name: str = name, **kw: Any) -> Any:
            args = tuple(a if type(a) in TRACKED or type(a) in ATOMS else ordinary(a) for a in args)
            n = node_of(self)
            if n is None and not any(type(a) in TRACKED for a in args):
                return consume(getattr(str, _name), plain(self), *args, **kw)
            kw = {k: pin(v) for k, v in kw.items()}
            f = lambda s, *a: getattr(s, _name)(*a, **kw)  # noqa: E731
            return lift(f, self, *args, op="." + _name, may_raise=_name in ("index", "rindex"))
        method.__name__ = name
        ns[name] = method
    ns["split"] = _split
    ns["rsplit"] = lambda self, sep=None, maxsplit=-1: _split(self, sep, maxsplit, "rsplit")
    ns["format"] = str_format
    ns["format_map"] = format_map
    ns["join"] = lambda self, it: join(self, it)
    ns["encode"] = lambda self, *a, **k: pin(self, "encoded to bytes").encode(*a, **k)
    ns["__add__"] = lambda self, o: concat([self, o]) if isinstance(o, str) else NotImplemented
    ns["__radd__"] = lambda self, o: concat([o, self]) if isinstance(o, str) else NotImplemented
    ns["__mul__"] = ns["__rmul__"] = lambda self, k: lift(operator.mul, self, k, op="*")
    ns["__mod__"] = percent
    ns["__getitem__"] = _getitem
    ns["__contains__"] = lambda self, o: contains(o, self)
    ns["__len__"] = lambda self: pin(lift(len, self, op="len"))
    ns["__iter__"] = lambda self: iter([self[i] for i in range(len(self))])
    ns["__bool__"] = _truth
    ns["__int__"] = lambda self: pin(to_int(self))
    ns["__float__"] = lambda self: pin(to_float(self))


def join(sep: Any, it: Any) -> Any:
    items = list(it)
    if type(sep) not in TRACKED and not any(type(x) in TRACKED for x in items):
        return sep.join(items)
    out: list = []
    for x in items:
        if not isinstance(x, str):
            return str.join(plain(sep), items)  # let CPython raise
        if out:
            out.append(sep)
        out.append(x)
    return concat(out)


def contains(x: Any, box: Any) -> bool:
    """``x in box`` for strings; other containers use ``==`` and ``hash``."""
    if isinstance(box, str) and isinstance(x, str) and (type(x) in TRACKED or type(box) in TRACKED):
        return bool(lift(operator.contains, box, x, op="contains"))
    if type(box) in _HASHED and node_of(x) is not None:
        return member(x, box)
    return x in box


def member(x: Any, box: Any) -> bool:
    """``today in HOLIDAYS``: ask when the answer changes, not when ``today`` does."""
    keys = _keys(box)
    return plain(x) in box if keys is None else bool(lift(_belongs, x, keys, op="in"))


def lookup_key(x: Any, box: Any) -> Any:
    """A key about to be looked up, observed only as far as the table can tell."""
    keys = _keys(box) if node_of(x) is not None else None
    if keys is None:
        return x  # its hash will be asked for, which observes it entirely
    pin(lift(_known, x, keys, op="known key"))
    return plain(x)


def _keys(box: Any) -> frozenset | None:
    try:
        return frozenset(map(plain, box)) if len(box) <= 10_000 else None
    except TypeError:
        return None


_HASHED = {set, frozenset, dict, type({}.keys())}


def _belongs(x: Any, keys: frozenset) -> bool:
    return x in keys


def _known(x: Any, keys: frozenset) -> str:
    return repr(x) if x in keys else ""


# --------------------------------------------------------------------------
# Class construction
# --------------------------------------------------------------------------


def _reduce(self: Any, *_: Any) -> Any:
    v = pin(self, "pickled or copied")
    return (type(v), (v,))


def _identity(x: Any) -> Any:
    return x


def _other(base: type, example: Any = None) -> Callable:
    """Attributes that we do not define: those of the genuine object, or an ``AttributeError`` like its own."""
    of_instances = {name for c in base.__mro__ for name in c.__dict__}
    of_class = {name for name in of_instances if isinstance(getattr(base, name), (base, _Method))}

    def get(self: Any, name: str) -> Any:
        if name in of_class:  # date.max, datetime.now
            return getattr(base, name)
        if name in of_instances:
            return getattr(pin(self), name)
        return getattr(self._v if example is None else example, name)
    return get


_Method = type(int.from_bytes)


def _box(cls: type, v: Any, n: Node | None) -> Any:
    self = object.__new__(cls)
    self._v, self._n = v, n
    if n is not None and n.trace.made is not None:
        n.trace.made.append(self)
    return self


def _number(base: type) -> type:
    """The class of numbers that may depend on the clock.

    Not a subclass of ``int`` or ``float``, or native code would read the value
    silently.  This way it has to call ``__index__`` or ``__float__``, where the
    reading is noticed.  ``isinstance`` and ``type(x)`` are answered as usual.
    """
    ns: dict[str, Any] = {
        "__slots__": ("_v", "_n"), "__class__": property(lambda self: base), "__module__": "builtins",
        "_make": classmethod(_box), "_plain": staticmethod(operator.attrgetter("_v")),
        "__new__": lambda cls, *a: base(*a),
        "__getattr__": _other(base, base())}
    _number_methods(ns, base)
    return _scalar(base, object, ns)


def _text() -> type:
    def make(cls: type, v: Any, n: Node | None) -> Any:
        self = str.__new__(cls, v)
        self._n = n
        return self

    ns: dict[str, Any] = {
        "__module__": "builtins", "_make": classmethod(make), "_plain": staticmethod(str.__str__),
        "__new__": lambda cls, v="", *a: make(cls, v, None), "__getattr__": _missing("str")}
    _string_methods(ns)
    return _scalar(str, str, ns)


def _scalar(base: type, parent: type, ns: dict) -> type:
    _compare_methods(ns, base)
    ns["__hash__"] = _hash
    ns["__reduce_ex__"] = _reduce
    ns["__copy__"] = lambda self: self
    ns["__deepcopy__"] = lambda self, memo: self
    ns["__repr__"] = lambda self: pin(to_repr(self))
    ns["__str__"] = lambda self: pin(to_str(self))
    ns["__format__"] = lambda self, spec: pin(format_value(self, spec))
    if base is str:
        ns["__str__"] = lambda self: pin(self)
    return type(base.__name__, (parent,), ns)


TInt, TFloat, TStr = _number(int), _number(float), _text()


# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------

_UNITS = ("year", "month", "day", "hour", "minute", "second", "microsecond")
_BOUNDS = {"month": (1, 12), "day": (1, 31), "hour": (0, 23), "minute": (0, 59), "second": (0, 59),
           "microsecond": (0, 999_999), "microseconds": (0, 999_999), "seconds": (0, 86_399)}
_CYCLE = {"hour": DAY, "minute": HOUR, "second": MINUTE}
_WITHIN = {**_CYCLE, "microsecond": SECOND, "day": FAR, "month": FAR}


def _day_mono(w: Node) -> Any:
    """Monotony of the *date* of a wall-clock node: offset changes seldom matter."""
    m = mono_of(w)
    if m and m[1] and w.kind == LIN and w.slope == 1 and only_tz(w.src):
        for q in w.src:
            try:
                v = q.arg.ev(0)
                if not q.tr.day_monotone(v if isinstance(v, int) else (v - EPOCH_UTC) // TICK):
                    return m
            except Exception:  # noqa: BLE001
                return m
        return UP
    return m


_PARENT = {"month": "year", "day": "month", "hour": "day", "minute": "hour", "second": "minute"}


def coarse(w: Node, unit: str) -> tuple:
    """Breaks of a function of ``w`` that only looks at ``unit`` and coarser."""
    if w.kind == LIN:
        return (*w.src, CalendarSource(w, unit))
    m = w.mono
    if m is None or not m[0] or GRAIN[unit] <= w.grain or _grain(m[1]) <= w.grain:
        return w.src
    zones = tuple(q for q in w.src if isinstance(q, (TzSource, TzWallSource)))
    return (*merge(m[1], zones), CalendarSource(w, unit))


def within(w: Node, unit: str) -> Any:
    """Monotony of a field that restarts with each new ``unit``."""
    if w.kind == STEP and w.mono is None or w.kind == LIN and not w.slope:
        return None
    m = _day_mono(w) if unit in ("year", "month", "week") else mono_of(w)
    return m and (m[0], merge(m[1], (CalendarSource(w, unit),)))


def staircase(f: Callable, w: Node, unit: str | None, op: str, args: tuple = (),
              mono: Any = None, layout: Any = None, cycle: int | None = None) -> Node:
    """A function of the wall clock that only looks at ``unit`` and coarser."""
    if unit is None or unit == "microsecond" and w.kind == LIN:
        return Node(f, (w, *args), STEP, (EVERY,), op=op, mono=mono, layout=layout)
    if w.kind == STEP:
        n = Node(f, (w, *args), STEP, coarse(w, unit), op=op, mono=mono, layout=layout)
        beat = w.beat
        if beat is None and cycle and cycle <= DAY and w.op == "+" and len(w.args) == 2 \
                and all(isinstance(a, Node) for a in w.args) and w.args[1].kind == STEP and w.args[1].tail >= DAY:
            beat = beat_of(w.args[0])  # whole days, however many, do not change the time of day
        if cycle and beat is not None:
            n.period, n.reset = cycle, beat
        return n
    if w.slope is None:
        return Node(f, (w, *args), STEP, (EVERY,), op=op, layout=layout)
    n = Node(f, (w, *args), STEP, (*w.src, CalendarSource(w, unit)), op=op, mono=mono, layout=layout)
    if cycle and w.slope == 1 and only_tz(w.src):
        n.period, n.reset = cycle, w.src
    return n


def _bounded(x: Any, name: str) -> Any:
    n = node_of(x)
    if n is not None:
        n.bounds = _BOUNDS.get(name)
    return x


def _still(x: Any, units: tuple = _UNITS) -> dict:
    """The fields of a date or a time that are the same whatever the clock says."""
    n = node_of(x)
    if n is not None:
        return {u: v for u, v in n.still.items() if u in units} if n.still else {}
    v = plain(x)
    return {u: getattr(v, u) for u in units if hasattr(v, u)}


def _day_is_still(n: Node) -> bool:
    return bool(n.still) and all(u in n.still for u in _UNITS[:3])


def _field(name: str) -> property:
    getter = operator.attrgetter(name)

    def get(self: Any) -> Any:
        n = node_of(self)
        v = getter(self._v)
        if n is None or n.still and name in n.still:
            return v
        w = wall(n) if isinstance(v, int) and type(self) is TDateTime else n
        if name == "microsecond" and w.kind == LIN and type(self) is TDateTime:
            return _bounded(wrap(v, Node(getter, (w,), LIN, (*w.src, CalendarSource(w, "second")), w.slope,
                                         None, ".microsecond")), name)
        mono = _day_mono(w) if name == "year" else within(w, _PARENT[name]) if name in _PARENT else None
        return _bounded(wrap(v, staircase(getter, w, name, "." + name, mono=mono, cycle=_CYCLE.get(name))), name)

    return property(get)


def _fold_sources(n: Node, tz: Any) -> tuple:
    """When ``fold`` may change: naive values keep the one of the zone they come from."""
    if tz is not None:
        return () if tz_fixed(tz) else (TzSource(n, tz), FoldSource(n, tz))
    return tuple(FoldSource(q.arg, q.tr.tz) for q in n.src if type(q) is TzSource)


def _fold(self: Any) -> int:
    n = node_of(self)
    v = self._v.fold
    if n is None:
        return v
    get = operator.attrgetter("fold")
    if n.kind == STEP:
        return wrap(v, lifted(get, (n,), ".fold"))
    return wrap(v, Node(get, (n,), STEP, (*n.src, *_fold_sources(n, n.ev(0).tzinfo)), op=".fold"))


_DIRECTIVE = {
    **dict.fromkeys("YyC", "year"), **dict.fromkeys("mbBh", "month"),
    **dict.fromkeys("djaAwuUWVxDFeG", "day"), "g": "day", **dict.fromkeys("HIpPkl", "hour"),
    **dict.fromkeys("MR", "minute"), **dict.fromkeys("ScXTrs", "second"), "f": "microsecond",
    **dict.fromkeys("zZ", "hour"), **dict.fromkeys("%nt", None),
}
_WIDTH = {"Y": 4, "m": 2, "d": 2, "H": 2, "M": 2, "S": 2, "f": 6, "y": 2, "j": 3, "%": 1, "I": 2}
_ORDER = "YmdHMSf"


def _scan_format(fmt: str) -> tuple[str | None, list | None, str | None, bool]:
    """Finest unit used, fixed-width layout, whether output sorts by time, whether it needs the zone."""
    finest, layout, pos, order, i, zone = -1, [], 0, "", 0, False
    while i < len(fmt):
        c = fmt[i]
        if c != "%" or i + 1 >= len(fmt):
            if layout is not None:
                layout.append((pos, pos + 1, None))
            pos, i = pos + 1, i + 1
            continue
        d, i = fmt[i + 1], i + 2
        flagged = d in "-_0^#123456789"  # how the C library pads, and in which case
        while d in "-_0^#123456789" and i < len(fmt):
            d, i = fmt[i], i + 1
        if flagged:
            layout, order = None, order + "?"
        if d not in _DIRECTIVE or flagged and d in "fzZ":  # %E, %O (eras may change any day), %:z…
            return "microsecond", None, None, True
        unit = _DIRECTIVE[d]
        zone = zone or d in "zZsc"
        if unit:
            finest = max(finest, _UNITS.index(unit))
        order += d if d != "%" else ""
        if d in _WIDTH and layout is not None:
            layout.append((pos, pos + _WIDTH[d], unit))
            pos += _WIDTH[d]
        else:
            layout = None
    # Zero-padded fields from coarse to fine: the text sorts like the time,
    # within the unit just above its first field.
    first = _ORDER.find(order) if order else -1
    sorts = None if first < 0 else ("", "year", "month", "day", "hour", "minute", "second")[first]
    return (_UNITS[finest] if finest >= 0 else None), layout, sorts, zone


def _sourced(layout: list | None, w: Node) -> list | None:
    if not layout or w.kind != LIN or w.slope is None:
        return None
    memo: dict = {None: ()}
    for _, _, u in layout:
        if u not in memo:
            memo[u] = (*w.src, EVERY if u == "microsecond" else CalendarSource(w, u))
    return [(a, b, memo[u]) for a, b, u in layout]


def _formatted(self: Any, f: Callable, args: tuple, unit: str, op: str, layout: list | None,
               sorts: str | None, need_tz: bool) -> Any:
    n = node_of(self)
    v = f(plain(self), *args)
    if n is None:
        return v
    w = wall(n) if type(self) is TDateTime else n
    arg = n if need_tz else w
    if unit == "microsecond" and w.kind == LIN:
        node = Node(f, (arg, *args), STEP, (EVERY,), op=op)
    else:
        node = staircase(f, w, unit, op, args)
        node.args = (arg, *args)
    if sorts == "":
        node.mono = _day_mono(w) if unit in ("year", "month", "day") else mono_of(w)
    elif sorts:
        node.mono = within(w, sorts)
    node.layout = _sourced(layout, w)
    return wrap(v, node)


def _strftime(self: Any, fmt: Any) -> Any:
    fmt = pin(fmt)
    if node_of(self) is None:
        return self._v.strftime(fmt)
    unit, layout, sorts, need_tz = _scan_format(fmt)
    if unit is None:
        return plain(self).strftime(fmt)
    return _formatted(self, self._base.strftime, (fmt,), unit, ".strftime", layout, sorts, need_tz)


_ISO_UNITS = [(0, 4, "year"), (4, 5, None), (5, 7, "month"), (7, 8, None), (8, 10, "day"),
              (10, 11, None), (11, 13, "hour"), (13, 14, None), (14, 16, "minute"),
              (16, 17, None), (17, 19, "second")]


def _isoformat(self: Any, sep: Any = "T", timespec: Any = "auto") -> Any:
    if node_of(self) is None:
        return self._v.isoformat(pin(sep), pin(timespec))
    ts = pin(timespec)
    unit = {"hours": "hour", "minutes": "minute", "seconds": "second"}.get(ts, "microsecond")
    n = node_of(self)
    naive = plain(self).tzinfo is None
    if unit == "microsecond" and n.kind == STEP:
        unit = "second"
    layout = _ISO_UNITS
    if unit in ("hour", "minute"):
        layout = _ISO_UNITS[:7 if unit == "hour" else 9]
    return _formatted(self, rdatetime.isoformat, (pin(sep), ts), unit, ".isoformat", layout,
                      "" if naive else None, not naive)


def _dt_add(self: Any, other: Any, sign: int = 1) -> Any:
    if not isinstance(other, rdelta):
        return NotImplemented
    tr = current()
    a, b = operand(self, tr), operand(other, tr)
    f = operator.add if sign > 0 else operator.sub
    ta, tb = isinstance(a, Node), isinstance(b, Node)
    v = attempt(f, (a, b), "+" if sign > 0 else "-", tr)
    if not ta and not tb:
        return v
    if ta and not tb and a.op in ("+", "-") and not isinstance(a.args[1], Node) \
            and isinstance(a.args[0], Node) and isinstance(a.args[1], rdelta) and isinstance(v, rdatetime):
        # (x ± c1) ± c2 → x + c: keeps loops over days from growing the tree.
        c = (a.args[1] if a.op == "+" else -a.args[1]) + (b if sign > 0 else -b)
        a, b, f, sign = a.args[0], c, operator.add, 1
    n = arith_node("+" if sign > 0 else "-", f, a, b, ta, tb)
    if n.kind == LIN and isinstance(v, rdatetime) and v.tzinfo is not None and not _fixed_node(a):
        # Aware arithmetic is wall-clock arithmetic: the instant moves with the offset.
        w = Node(f, (wall(a) if isinstance(a, Node) else strip_tz(a), b), LIN,
                 union((wall(a) if isinstance(a, Node) else a, b)), n.slope, None, n.op)
        n = Node(_attach, (w, v.tzinfo), LIN, (*w.src, TzWallSource(w, v.tzinfo)), n.slope, None, "id")
    if not isinstance(v, rdatetime) and n.kind == LIN:  # date ± moving timedelta
        n = lifted(f, (a, b), n.op)
        days = GridSource(b, DAY) if isinstance(b, Node) else None
        if days is not None:
            days.owner = n
            n.src = (*b.src, days)
            n.mono = mono_of(b) if sign > 0 else neg(mono_of(b))
    if ta and not tb and n.kind == STEP:
        n.beat = beat_of(a)
    if isinstance(v, rdatetime) and (b.tail >= DAY if tb else not plain(other) % rdelta(1)):
        n.still = _still(self, _UNITS[3:])
    return wrap(v, n)


def _attach(d: rdatetime, tz: Any) -> rdatetime:
    return d.replace(tzinfo=tz)


def _fixed_node(a: Any) -> bool:
    v = a.ev(0) if isinstance(a, Node) else a
    return tz_fixed(getattr(v, "tzinfo", None))


def _dt_sub(self: Any, other: Any) -> Any:
    if isinstance(other, rdelta):
        return _dt_add(self, other, -1)
    if not isinstance(other, rdate):
        return NotImplemented
    tr = current()
    a, b = operand(self, tr), operand(other, tr)
    ta, tb = isinstance(a, Node), isinstance(b, Node)
    v = (a.ev(0) if ta else a) - (b.ev(0) if tb else b)
    if not ta and not tb:
        return v
    n = arith_node("-", operator.sub, a, b, ta, tb)
    together = beside(a, b)
    if together is not None:
        n.period, n.reset = DAY, together
    return wrap(v, n)


def _dt_rsub(self: Any, other: Any) -> Any:
    if not isinstance(other, rdate):
        return NotImplemented
    return _dt_sub(other, self)


def _replace(self: Any, *args: Any, **kw: Any) -> Any:
    names = {TDateTime: (*_UNITS, "tzinfo"), TDate: _UNITS[:3],
             TTime: (*_UNITS[3:], "tzinfo")}[type(self)]
    kw = {**dict(zip(names, args)), **kw}
    n = node_of(self)
    if n is None and not any(type(v) in TRACKED for v in kw.values()):
        return self._v.replace(**kw)
    if n is not None:  # its own year, its own month…: libraries often put them back
        kw = {u: x for u, x in kw.items() if (o := node_of(x)) is None or o.op != "." + u or len(o.args) != 1
              or o.args[0] is not n and o.args[0] is not n.wall}
        if not kw:
            return self
    tr = current()
    keys = tuple(kw)
    ops = [operand(v, tr) for v in kw.values()]
    f = lambda d, *vals: d.replace(**dict(zip(keys, vals)))  # noqa: E731
    me = n if n is not None else plain(self)
    extra = [o for o in ops if isinstance(o, Node)]
    src0 = None
    if n is not None and n.kind == LIN and n.slope and type(self) is TDateTime \
            and all(o.kind == STEP for o in extra):
        w0 = wall(n)  # whether replace() fails is decided by the date alone
        src0 = (*w0.src, *union(extra), CalendarSource(w0, "day"))
    elif n is not None and n.kind == STEP and type(self) is TDateTime and all(o.kind == STEP for o in extra):
        src0 = merge(coarse(wall(n), "day"), union(extra))
    v = attempt(f, (me, *ops), ".replace", tr, src0)
    node = None
    if n is not None and n.kind == STEP and n.mono and not extra and type(self) is not TTime \
            and not set(keys) <= set(_UNITS[:3]):
        fields = _UNITS if type(self) is TDateTime else _UNITS[:3]
        node = lifted(f, (me, *ops), ".replace")
        i = min((fields.index(u) for u in keys if u in fields), default=0)
        # What follows the first replaced field no longer moves: a longer staircase.
        if i and set(kw) <= set(fields) and tz_fixed(getattr(v, "tzinfo", None)) \
                and all(u in kw or n.tail >= _WITHIN[u] for u in fields[i:]):
            node.src, node.mono = coarse(wall(n) if type(self) is TDateTime else n, fields[i - 1]), n.mono
            node.tail = min(DAY, GRAIN[fields[i - 1]])
    elif n is not None and n.kind == STEP and n.mono and type(self) is TDateTime and set(keys) <= set(_UNITS[:3]) \
            and all(o.kind == STEP for o in extra) and tz_fixed(v.tzinfo):
        node = lifted(f, (me, *ops), ".replace")  # another day: time still goes the same way within it
        node.mono = (n.mono[0], merge(merge(n.mono[1], union(extra)), (CalendarSource(wall(n), "day"),)))
        node.tail = n.tail
    elif n is None or n.kind == STEP or any(o.kind == LIN for o in extra):
        node = lifted(f, (me, *ops), ".replace")
    else:
        w = wall(n) if type(self) is TDateTime else n
        fields = _UNITS if type(self) is TDateTime else _UNITS[3:]
        changed = [u for u in fields if u in kw]
        kept = [u for u in fields if u not in kw]
        src = [*w.src, *union(extra)]
        if not kept:
            node = Node(f, (me, *ops), STEP, tuple(union(extra)), op=".replace")
        elif kept[-1] != "microsecond":
            src.append(CalendarSource(w, kept[-1]) if type(self) is TDateTime else EVERY)
            if "fold" not in kw and type(self) is TDateTime:
                src.extend(_fold_sources(n, n.ev(0).tzinfo))
            mono = None
            if not extra and changed == list(fields[len(kept):]) and tz_fixed(v.tzinfo):
                mono = _day_mono(w) if kept[-1] in ("year", "month", "day") else mono_of(w)
            node = Node(f, (me, *ops), STEP, tuple(src), op=".replace", mono=mono)
            if not extra and changed == list(fields[len(kept):]):
                node.tail = min(DAY, GRAIN[kept[-1]])
                if type(self) is TDateTime and set(kw) == set(changed) and not any(kw.values()) \
                        and kept[-1] in ("day", "hour", "minute", "second"):
                    node.cut = GRAIN[kept[-1]]
        else:
            if changed:
                # A new year moves 29 February: the result only follows the clock
                # within a month, not across the end of February.
                unit = "month" if changed[-1] == "year" else changed[-1]
                src.append(CalendarSource(w, unit) if type(self) is TDateTime else EVERY)
            tz = kw.get("tzinfo", getattr(v, "tzinfo", None))
            if tz is not None and not tz_fixed(tz):
                src.append(TzWallSource(w, tz))
                if "fold" not in kw:
                    src.extend(_fold_sources(n, n.ev(0).tzinfo))
            node = Node(f, (me, *ops), LIN, tuple(src), n.slope,
                        mono_of(n) if not changed and not extra and tz_fixed(tz) else None, ".replace")
    if extra or any(u in kw for u in _UNITS[:3]) and not (keys == ("day",) and plain(kw["day"]) <= 28):
        check = node if src0 is None else Node(f, (me, *ops), STEP, src0, op=".replace")
        node.trace.observe("ok", check, None, True)
    if n is not None and node.kind == STEP and not extra and type(self) is TDateTime \
            and set(keys) <= {*_UNITS[3:], "tzinfo", "fold"} and tz_fixed(v.tzinfo):
        node.beat = beat_of(wall(n))
    if node is not None:
        node.still = {**{u: x for u, x in _still(self).items() if u not in kw},
                      **{u: x for u, x in kw.items() if u in _UNITS and type(x) is int}}
    return wrap(v, node)


def _timestamp(self: Any) -> Any:
    n = node_of(self)
    v = rdatetime.timestamp(plain(self))
    if n is None:
        return v
    if n.kind == STEP:
        return wrap(v, lifted(rdatetime.timestamp, (n,), ".timestamp()", mono=mono_of(n)))
    src = n.src
    mono = mono_of(n)
    if plain(self).tzinfo is None:
        src = (*src, TzWallSource(n, None), *_fold_sources(n, None))
        if TzTransitions.of(None).settled:
            src = n.src
        else:
            mono = None
    slope = None if n.slope is None else n.slope / 1e6
    return wrap(v, Node(rdatetime.timestamp, (n,), LIN, src, slope, mono, ".timestamp()"))


def _astimezone(self: Any, tz: Any = None) -> Any:
    n = node_of(self)
    if n is None:
        return self._v.astimezone(tz)
    v = plain(self).astimezone(tz)
    f = rdatetime.astimezone
    if n.kind == STEP:
        return wrap(v, lifted(f, (n, tz), ".astimezone"))
    if plain(self).tzinfo is None:
        src = (*n.src, TzWallSource(n, None))
        return wrap(v, Node(f, (n, tz), LIN, src, n.slope, None, ".astimezone"))
    return wrap(v, Node(f, (n, tz), LIN, n.src, n.slope, mono_of(n), ".astimezone"))


def _to_date(self: Any) -> Any:
    n = node_of(self)
    v = rdatetime.date(plain(self))
    if n is None:
        return v
    w = wall(n)
    node = staircase(rdatetime.date, w, "day", ".date()", mono=_day_mono(w))
    node.beat, node.still = beat_of(w), _still(self, _UNITS[:3])
    return wrap(v, node)


def _to_time(self: Any, method: str = "time") -> Any:
    n = node_of(self)
    f = getattr(rdatetime, method)
    v = f(plain(self))
    if n is None:
        return v
    w = wall(n)
    arg = n if method == "timetz" else w
    if w.kind == STEP or w.slope is None:
        node = lifted(f, (arg,), f".{method}()")
        node.still = _still(self, _UNITS[3:])
        return wrap(v, node)
    node = Node(f, (arg,), LIN, (*w.src, CalendarSource(w, "day")), w.slope, None, f".{method}()")
    if w.slope == 1 and only_tz(w.src):
        node.period, node.reset = DAY, w.src
    return wrap(v, node)


def _dated(name: str, unit: str, cycle: int | None = None, mono: bool = False) -> Callable:
    """A method that only looks at the date."""
    def method(self: Any) -> Any:
        n = node_of(self)
        f = getattr(self._base, name)
        if n is None or _day_is_still(n):
            return f(self._v)
        w = wall(n) if type(self) is TDateTime else n
        m = _day_mono(w) if mono else within(w, "week") if cycle else None
        node = staircase(f, w, unit, f".{name}()", mono=m, cycle=cycle)
        return wrap(f(plain(self)), node)
    method.__name__ = name
    return method


def _isocalendar(self: Any) -> Any:
    n = node_of(self)
    base = self._base
    if n is None or _day_is_still(n):
        return self._v.isocalendar()
    w = wall(n) if type(self) is TDateTime else n
    v = plain(self).isocalendar()
    parts = []
    for i, name in enumerate(("year", "week", "weekday")):
        f = lambda d, i=i: base.isocalendar(d)[i]  # noqa: E731
        parts.append(wrap(v[i], staircase(f, w, "day", f".isocalendar().{name}")))
    return _IsoCalendar(parts)


class _IsoCalendar(tuple):
    __slots__ = ()
    year = property(lambda self: self[0])
    week = property(lambda self: self[1])
    weekday = property(lambda self: self[2])


def _timetuple(self: Any, utc: bool = False) -> Any:
    n = node_of(self)
    name = "utctimetuple" if utc else "timetuple"
    v = getattr(self._v, name)()
    if n is None:
        return v
    if utc and plain(self).tzinfo is not None:
        n = operand(_astimezone(self, UTC), n.trace)
    w = wall(n) if type(self) is TDateTime else n
    return struct_from(w, v, utc)


_STRUCT = (("tm_year", "year"), ("tm_mon", "month"), ("tm_mday", "day"), ("tm_hour", "hour"),
           ("tm_min", "minute"), ("tm_sec", "second"), ("tm_wday", "day"), ("tm_yday", "day"),
           ("tm_isdst", "hour"))


_IN_STRUCT = {unit: "." + name for name, unit in _STRUCT[:6]}


def struct_from(w: Node, v: Any, utc: bool = False) -> Any:
    """A ``struct_time`` look-alike whose fields are tracked."""
    parts = []
    for i, (name, unit) in enumerate(_STRUCT):
        if name == "tm_isdst" or w.still and (unit in w.still if i < 6 else _day_is_still(w)):
            parts.append(v[i])
            continue
        f = lambda d, i=i: d.timetuple()[i]  # noqa: E731
        cycle = WEEK if name == "tm_wday" else _CYCLE.get(unit)
        parts.append(wrap(v[i], staircase(f, w, unit, "." + name, cycle=cycle,
                                          mono=_day_mono(w) if i == 0 else within(w, _PARENT[unit])
                                          if i < 6 else within(w, "week" if i == 6 else "year"))))
    out = TStruct(parts)
    out.tm_zone, out.tm_gmtoff = v.tm_zone, v.tm_gmtoff
    out._wall = w
    return out


class TStruct(tuple):
    """Stands for ``time.struct_time``, which cannot be subclassed."""

    n_fields, n_sequence_fields, n_unnamed_fields = 11, 9, 0

    def __repr__(self) -> str:
        return repr(_struct_time(tuple(self)))

    def __reduce__(self) -> Any:
        return remade(self, list(map(plain, self))).__reduce__()


for _i, (_name, _) in enumerate(_STRUCT):
    setattr(TStruct, _name, property(operator.itemgetter(_i)))


def _reassembled(cls: type, args: tuple, kw: dict) -> Any:
    """``datetime(t.year, t.month, t.day, …)``: the value ``t`` taken apart and rebuilt.

    Date libraries do this all the time; recognising it keeps the result a
    simple function of the clock instead of one that seems to move every µs.
    """
    names = (*_UNITS, "tzinfo") if cls is TDateTime else _UNITS[:3]
    if len(args) > len(names):
        return None
    given = {**dict(zip(names, args)), **kw}
    source, rest, last = None, {}, 0
    for i, u in enumerate(_UNITS[:7 if cls is TDateTime else 3]):
        v = given.pop(u, 0)
        n = node_of(v)
        if n is None:
            rest[u] = v
        elif n.op in ("." + u, _IN_STRUCT.get(u)) and len(n.args) == 1 and (source is None or n.args[0] is source):
            source, last = n.args[0], i
        else:
            return None
    tz, fold = given.pop("tzinfo", None), given.pop("fold", 0)
    if source is None or given or type(source.ev(0)) not in (rdatetime, rdate) \
            or not all(isinstance(v, int) for v in rest.values()):
        return None
    if source.still:
        rest = {u: v for u, v in rest.items() if source.still.get(u) != v}
    if any(u in rest for u in _UNITS[:last]):
        return None
    if type(source.ev(0)) is rdate:
        if node_of(fold) is not None:
            return None
        day = TDate._make(source.ev(0), source)
        if any(u in rest for u in _UNITS[:3]):
            day = day.replace(**{u: x for u, x in rest.items() if u in _UNITS[:3]})
        return day if cls is not TDateTime else _combine(
            rdatetime, day, rtime(*[rest.get(u, 0) for u in _UNITS[3:]], tzinfo=tz, fold=fold))
    if cls is not TDateTime:
        rest.update(hour=0, minute=0, second=0, microsecond=0)
    whole = TDateTime._make(source.ev(0), source).replace(**rest, tzinfo=tz, fold=fold)
    return whole if cls is TDateTime else whole.date()


_DELTA = ("days", "seconds", "microseconds", "milliseconds", "minutes", "hours", "weeks")


def _multiple(o: Any, name: str) -> int:
    """What a field of ``timedelta(…)`` is always a multiple of."""
    if not isinstance(o, Node):
        return DAY
    if type(o.ev(0)) is not int:
        return 0
    return {"days": DAY, "weeks": DAY, "hours": HOUR, "minutes": MINUTE, "seconds": SECOND}.get(name, 0)


_TIME = ("hour", "minute", "second", "microsecond", "tzinfo")
_DATETIME = ("year", "month", "day", *_TIME)


def _always_valid(o: Node, name: str) -> bool:
    """Whether an hour is made from an hour, and so on: it cannot fail, whatever the other fields."""
    ok = _BOUNDS[name] if name in _TIME[:4] else None
    return bool(ok and o.bounds and ok[0] <= o.bounds[0] and o.bounds[1] <= ok[1])


def _construct(cls: type, base: type, args: tuple, kw: dict) -> Any:
    """``datetime(...)``, ``date(...)``, ``timedelta(...)`` with any tracked field."""
    if any(type(a) in TRACKED for a in args) or any(type(a) in TRACKED for a in kw.values()):
        if cls is TDateTime or cls is TDate:
            whole = _reassembled(cls, args, kw)
            if whole is not None:
                return whole
        tr = current()
        keys = tuple(kw)
        ops = [operand(a, tr) for a in (*args, *kw.values())]
        nodes = [o for o in ops if isinstance(o, Node)]
        k = len(args)
        f = lambda *v: base(*v[:k], **dict(zip(keys, v[k:])))  # noqa: E731
        v = attempt(f, ops, base.__name__, tr)
        if nodes:
            if base is rdelta and any(n.kind == LIN for n in nodes):
                scale = {"days": DAY, "seconds": 1e6, "microseconds": 1, "milliseconds": 1e3,
                         "minutes": 60e6, "hours": 3600e6, "weeks": WEEK}
                names = [*_DELTA[:k], *keys]
                slope: Any = 0
                for name, o in zip(names, ops):
                    if isinstance(o, Node) and o.kind == LIN:
                        slope = None if slope is None or o.slope is None else slope + o.slope * scale[name]
                mono = functools.reduce(add_mono, map(mono_of, nodes))
                n = Node(f, ops, LIN, union(ops), slope, mono, "timedelta")
            else:
                n = lifted(f, ops, base.__name__)
                if base is rdelta:
                    n.mono = functools.reduce(add_mono, map(mono_of, nodes))
                    n.tail = min(_multiple(o, name) for o, name in zip(ops, [*_DELTA[:k], *keys]))
                else:
                    names = [*(_TIME if base is rtime else _DATETIME)[:k], *keys]
                    doubtful = [o.ev(0) if isinstance(o, Node) and _always_valid(o, name) else o
                                for o, name in zip(ops, names)]
                    if any(isinstance(o, Node) for o in doubtful):
                        tr.observe("ok", lifted(f, doubtful, base.__name__), None, True)
                    n.still = {**(dict.fromkeys(_UNITS[3:], 0) if base is not rdate else {}),
                               **{name: getattr(v, name) for name, o in zip(names, ops)
                                  if name in _UNITS and not isinstance(o, Node)}}
                    for name, o in zip(names, ops):
                        if isinstance(o, Node):
                            n.still.pop(name, None)
            return wrap(v, n)
        args, kw = tuple(plain(a) for a in args), {k_: plain(x) for k_, x in kw.items()}
    return base(*args, **kw)


def _date_common(ns: dict, real: type) -> None:
    """Dates pass for genuine ones in the same way as numbers, see :func:`_number`."""
    _compare_methods(ns, real)
    ns.update({
        "__slots__": ("_v", "_n"), "__class__": property(lambda self: real), "__module__": "datetime",
        "__qualname__": real.__name__, "__doc__": real.__doc__, "_base": real,
        "_make": classmethod(_box), "_plain": staticmethod(operator.attrgetter("_v")),
        "__new__": lambda cls, *a, **k: _construct(cls, real, a, k),
        "__hash__": _hash, "__str__": lambda self: pin(to_str(self)), "__repr__": lambda self: repr(pin(self)),
        "__format__": lambda self, spec: pin(format_value(self, spec)),
        "__copy__": lambda self: self, "__deepcopy__": lambda self, memo: self,
        "__reduce_ex__": lambda self, protocol: pin(self, "pickled").__reduce_ex__(protocol),
        "__getattr__": _other(real),
    })


# -- clock-reading constructors, filled in by :mod:`.clock` ------------------

class ClockHooks:
    now: Callable[..., Any]
    today: Callable[..., Any]
    utcnow: Callable[..., Any]


def _raw(real: type, name: str) -> Any:
    """The genuine class method, kept from before ``install`` puts ours in its place."""
    return next(c.__dict__[name] for c in real.__mro__ if name in c.__dict__)


_FROM_TIMESTAMP, _FROM_UTC = _raw(rdatetime, "fromtimestamp"), _raw(rdatetime, "utcfromtimestamp")
_COMBINE = _raw(rdatetime, "combine")
_from_seconds, _combined = rdatetime.fromtimestamp, rdatetime.combine


def _from_timestamp(cls: type, t: Any, tz: Any = None, utc: bool = False) -> Any:
    if type(t) not in TRACKED or cls is not rdatetime:
        return _FROM_UTC.__get__(None, cls)(pin(t)) if utc else _FROM_TIMESTAMP.__get__(None, cls)(pin(t), tz)
    tr = current()
    n = operand(t, tr)
    if utc:
        f = lambda x: _from_seconds(x, UTC).replace(tzinfo=None)  # noqa: E731
    else:
        f = lambda x: _from_seconds(x, tz)  # noqa: E731
    v = f(plain(t))
    if not isinstance(n, Node):
        return v
    if n.kind == STEP:
        return wrap(v, lifted(f, (n,), "utcfromtimestamp" if utc else "fromtimestamp"))
    slope = None if n.slope is None else round(n.slope * 1e6, 9)
    src, mono = n.src, mono_of(n)
    if tz is None and not utc:
        abs_node = Node(lambda x: _from_seconds(x, UTC), (n,), LIN, n.src, slope, mono_of(n), "id")
        tzs = TzSource(abs_node, None)
        if not tzs.tr.settled:
            src, mono = (*src, tzs), None
    return wrap(v, Node(f, (n,), LIN, src, int(slope) if slope and slope == int(slope) else slope,
                        mono, "fromtimestamp"))


def _lifted_classmethod(name: str, real: type) -> Callable:
    raw = _raw(real, name)
    f = raw.__get__(None, real)

    def method(cls: type, *args: Any, **kw: Any) -> Any:
        kw = {k: pin(v) for k, v in kw.items()}
        if cls is not real or not any(type(a) in TRACKED and a._n is not None for a in args):
            return raw.__get__(None, cls)(*map(pin, args), **kw)
        return lift(f if not kw else functools.partial(f, **kw), *args, op=name, may_raise=True)
    method.__name__ = name
    return method


def _combine(cls: type, d: Any, t: Any, tzinfo: Any = True) -> Any:
    extra = () if tzinfo is True else (tzinfo,)
    if node_of(d) is None and node_of(t) is None or cls is not rdatetime:
        return _COMBINE.__get__(None, cls)(pin(d), pin(t), *extra)
    tr = current()
    a, b = operand(d, tr), operand(t, tr)
    v = _combined(plain(d), plain(t), *extra)
    n = lifted(_combined, (a, b, *extra), "combine",
               mono=mono_of(a) if not isinstance(b, Node) and tz_fixed(v.tzinfo) else None)
    if isinstance(b, Node) and b.kind == LIN:
        n = Node(_combined, (a, b, *extra), LIN, union((a, b)), b.slope, None, "combine")
    n.still = {**_still(d, _UNITS[:3]), **_still(t, _UNITS[3:])}
    beat = beat_of(a) if isinstance(a, Node) else None
    if beat is not None and not isinstance(b, Node):
        n.beat = beat
    elif beat is not None and b.period and not DAY % b.period:
        n.beat = merge(beat, b.reset)
    return wrap(v, n)


_DATE_FROM_TIMESTAMP = _raw(rdate, "fromtimestamp")


def _date_from_timestamp(cls: type, t: Any) -> Any:
    if type(t) not in TRACKED or cls is not rdate:
        return _DATE_FROM_TIMESTAMP.__get__(None, cls)(pin(t))
    v = _from_timestamp(rdatetime, t)
    return v.date()


def _date_ns() -> dict:
    ns: dict[str, Any] = {}
    _date_common(ns, rdate)
    for u in _UNITS[:3]:
        ns[u] = _field(u)
    ns["replace"] = ns["__replace__"] = _replace
    ns["strftime"] = _strftime

    def isoformat(self: Any) -> Any:
        return _formatted(self, rdate.isoformat, (), "day", ".isoformat()",
                          _ISO_UNITS[:5], "", False)
    ns["isoformat"] = isoformat
    ns["__add__"] = ns["__radd__"] = _dt_add
    ns["__sub__"], ns["__rsub__"] = _dt_sub, _dt_rsub
    ns["weekday"] = _dated("weekday", "day", WEEK)
    ns["isoweekday"] = _dated("isoweekday", "day", WEEK)
    ns["toordinal"] = _dated("toordinal", "day", mono=True)
    ns["ctime"] = _dated("ctime", "day")
    ns["isocalendar"] = _isocalendar
    ns["timetuple"] = _timetuple
    return ns


def _datetime_ns() -> dict:
    ns: dict[str, Any] = {"tzinfo": property(lambda self: self._v.tzinfo)}
    _date_common(ns, rdatetime)
    for u in _UNITS:
        ns[u] = _field(u)
    ns["fold"] = property(_fold)
    ns["replace"] = ns["__replace__"] = _replace
    ns["strftime"], ns["isoformat"] = _strftime, _isoformat
    ns["__add__"] = ns["__radd__"] = _dt_add
    ns["__sub__"], ns["__rsub__"] = _dt_sub, _dt_rsub
    ns["timestamp"], ns["astimezone"] = _timestamp, _astimezone
    ns["date"], ns["time"] = _to_date, _to_time
    ns["timetz"] = lambda self: _to_time(self, "timetz")
    ns["weekday"] = _dated("weekday", "day", WEEK)
    ns["isoweekday"] = _dated("isoweekday", "day", WEEK)
    ns["toordinal"] = _dated("toordinal", "day", mono=True)
    ns["ctime"] = _dated("ctime", "second")
    ns["isocalendar"], ns["timetuple"] = _isocalendar, _timetuple
    ns["utctimetuple"] = lambda self: _timetuple(self, True)

    def tz_method(name: str) -> Callable:
        real = getattr(rdatetime, name)

        def method(self: Any) -> Any:
            n = node_of(self)
            v = real(plain(self))
            if n is None or v is None:
                return v
            w = wall(n)
            src = w.src if n.kind == LIN else n.src
            node = Node(real, (n,), STEP, src, op=f".{name}()")
            return wrap(v, node)
        return method
    for name in ("utcoffset", "dst", "tzname"):
        ns[name] = tz_method(name)
    return ns


# -- time of day -------------------------------------------------------------

def _time_field(name: str) -> property:
    getter = operator.attrgetter(name)
    unit = {"hour": HOUR, "minute": MINUTE, "second": 1_000_000}.get(name)

    def get(self: Any) -> Any:
        n = node_of(self)
        v = getter(self._v)
        if n is None:
            return v
        if n.kind == STEP or unit is None:
            return wrap(v, lifted(getter, (n,), "." + name))
        grid = GridSource(n, unit)
        grid.owner = out = Node(getter, (n,), STEP, (*n.src, grid), op="." + name,
                                mono=mono_of(n) if name == "hour" else None)
        out.period, out.reset = n.period, n.reset
        return wrap(v, out)
    return property(get)


def _time_ns() -> dict:
    ns: dict[str, Any] = {"tzinfo": property(lambda self: self._v.tzinfo)}
    _date_common(ns, rtime)
    for u in _UNITS[3:]:
        ns[u] = _time_field(u)
    ns["replace"] = ns["__replace__"] = _replace
    ns["strftime"] = lambda self, fmt: lift(rtime.strftime, self, fmt, op=".strftime")
    ns["isoformat"] = lambda self, timespec="auto": lift(rtime.isoformat, self, timespec,
                                                         op=".isoformat")
    return ns


# -- durations -----------------------------------------------------------------

def _delta_field(name: str, unit: int) -> property:
    getter = operator.attrgetter(name)

    def get(self: Any) -> Any:
        if node_of(self) is None:
            return getter(self._v)
        n = node_of(self)
        if n is not None and n.kind == STEP and name != "days":
            node, m = lifted(getter, (n,), "." + name), n.mono
            if m and m[0]:
                size = DAY if name == "seconds" else SECOND
                whole = lifted(operator.floordiv, (n, rdelta(microseconds=size)), "//", mono=m)
                node.mono = (m[0], merge(m[1], (ChangeSource(whole, size),)))
            return _bounded(wrap(getter(plain(self)), node), name)
        out = _bounded(to_grid(getter, self, unit, op="." + name), name)
        n, arg = node_of(out), node_of(self)
        if n is not None and name != "days":
            m = mono_of(arg)
            if arg.kind == LIN and m:
                grid = GridSource(arg, DAY if name == "seconds" else 1_000_000)
                grid.owner = Node(operator.floordiv, (arg, rdelta(microseconds=grid.unit)), STEP,
                                  (*arg.src, grid), op="//")
                n.mono = (m[0], merge(m[1], (grid,)))
            else:
                n.mono = None
        return out
    return property(get)


def _delta_arith(sym: str, f: Callable, a: Any, b: Any) -> Any:
    tr = current()
    na, nb = operand(a, tr), operand(b, tr)
    ta, tb = isinstance(na, Node), isinstance(nb, Node)
    pa, pb = (na.ev(0) if ta else na), (nb.ev(0) if tb else nb)
    v = attempt(f, (na, nb), sym, tr)
    if not ta and not tb:
        return v
    if sym in ("*", "/") and ta != tb:
        n, c = (na, pb) if ta else (nb, pa)
        k: Any = c
        if isinstance(c, rdelta):
            k = c // TICK
        if n.kind == LIN and k and not (sym == "/" and tb):
            slope = None if n.slope is None else (n.slope * k if sym == "*" else n.slope / k)
            return wrap(v, Node(f, (na, nb), LIN, n.src, slope, mono_of(n) if k > 0 else neg(mono_of(n)), sym))
        if n.kind == STEP and ta and k:
            return wrap(v, lifted(f, (na, nb), sym, mono=mono_of(n) if k > 0 else neg(mono_of(n))))
    if sym in ("//", "%") and ta and not tb and na.kind == LIN and pb:
        unit = abs(pb // TICK) if isinstance(pb, rdelta) else abs(pb)
        grid = GridSource(na, unit)
        src = (*na.src, grid)
        positive = pb > rdelta(0) if isinstance(pb, rdelta) else pb > 0
        mono = mono_of(na) if positive else neg(mono_of(na))
        floor = Node(operator.floordiv, (na, nb), STEP, src, None, mono, "//")
        grid.owner = floor
        return wrap(v, floor if sym == "//" else Node(f, (na, nb), LIN, src, na.slope, None, "%"))
    if sym in ("+", "-"):
        return wrap(v, arith_node(sym, f, na, nb, ta, tb))
    return wrap(v, _maybe_zero(sym, lifted(f, (na, nb), sym), tb))


def _delta_ns() -> dict:
    ns: dict[str, Any] = {}
    _date_common(ns, rdelta)
    ns["days"] = _delta_field("days", DAY)
    ns["seconds"] = _delta_field("seconds", 1_000_000)
    ns["microseconds"] = _delta_field("microseconds", 1)
    ns["__bool__"] = _truth

    def total_seconds(self: Any) -> Any:
        n = node_of(self)
        v = rdelta.total_seconds(plain(self))
        if n is None:
            return v
        if n.kind == STEP:
            return wrap(v, lifted(rdelta.total_seconds, (n,), ".total_seconds()", mono=mono_of(n)))
        slope = None if n.slope is None else n.slope / 1e6
        return wrap(v, Node(rdelta.total_seconds, (n,), LIN, n.src, slope, mono_of(n), ".total_seconds()"))
    ns["total_seconds"] = total_seconds

    def binary(sym: str, f: Callable, others: tuple) -> tuple[Callable, Callable]:
        def fwd(self: Any, o: Any) -> Any:
            if isinstance(o, rdate) and sym == "+":
                return _dt_add(o, self)
            if isinstance(o, rdate) or not isinstance(o, others):
                return NotImplemented
            return _delta_arith(sym, f, self, o)

        def rev(self: Any, o: Any) -> Any:
            if isinstance(o, rdate) and sym in "+-":  # a genuine date on the left
                return _dt_add(o, self, 1 if sym == "+" else -1)
            if isinstance(o, rdate) or not isinstance(o, others):
                return NotImplemented
            return _delta_arith(sym, f, o, self)
        return fwd, rev
    ns["__add__"], ns["__radd__"] = binary("+", operator.add, (rdelta,))
    ns["__sub__"], ns["__rsub__"] = binary("-", operator.sub, (rdelta,))
    ns["__mul__"], ns["__rmul__"] = binary("*", operator.mul, (int, float))
    ns["__truediv__"], ns["__rtruediv__"] = binary("/", operator.truediv, (rdelta, int, float))
    ns["__floordiv__"], ns["__rfloordiv__"] = binary("//", operator.floordiv, (rdelta, int))
    ns["__mod__"], ns["__rmod__"] = binary("%", operator.mod, (rdelta,))
    ns["__divmod__"] = lambda self, o: (self // o, self % o) if isinstance(o, rdelta) else NotImplemented
    ns["__rdivmod__"] = lambda self, o: (o // self, o % self) if isinstance(o, rdelta) else NotImplemented
    ns["__neg__"] = lambda self: _delta_arith("*", operator.mul, self, -1)
    ns["__pos__"] = lambda self: self
    ns["__abs__"] = to_abs
    return ns


TDate = type("date", (), _date_ns())
TTime = type("time", (), _time_ns())
TDelta = type("timedelta", (), _delta_ns())
TDateTime = type("datetime", (), _datetime_ns())

TRACKED = frozenset({TInt, TFloat, TStr, TDate, TTime, TDelta, TDateTime})
WRAPPERS = {int: TInt, float: TFloat, str: TStr, rdate: TDate, rtime: TTime, rdelta: TDelta,
            rdatetime: TDateTime}

#: Class methods that take the place of the genuine ones, in ``datetime.datetime`` itself.
REPLACED: dict[type, dict[str, Callable]] = {
    rdatetime: {"now": lambda cls, tz=None: ClockHooks.now(cls, tz), "utcnow": lambda cls: ClockHooks.utcnow(cls),
                "fromtimestamp": _from_timestamp, "combine": _combine,
                "utcfromtimestamp": lambda cls, t: _from_timestamp(cls, t, None, True)},
    rdate: {"today": lambda cls: ClockHooks.now(cls, None) if issubclass(cls, rdatetime) else ClockHooks.today(cls),
            "fromtimestamp": _date_from_timestamp},
    rtime: {},
}
for _c in REPLACED:
    REPLACED[_c].update({_name: _lifted_classmethod(_name, _c) for _name in ("strptime", "fromisoformat")
                         if _name in _c.__dict__})
#: These take numbers, which native code cannot read unnoticed: replaced where the code is rewritten only.
FOLLOWED = {_c: {_name: _lifted_classmethod(_name, _c) for _name in ("fromordinal", "fromisocalendar")}
            for _c in (rdate, rdatetime)}


def __dir__() -> list[str]:
    return ["wrap"]  # see nodes.__dir__
