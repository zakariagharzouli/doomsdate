"""Source rewriting: keep track of values across the few C-level blind spots.

Subclassing ``int``/``str``/``datetime`` lets CPython call us back for most
operations, but not for f-strings, ``"%d" % x``, ``float < int_subclass``,
list indexing, nor for calls into C functions.  The transformer replaces those
expressions by calls to small helpers which behave identically and stay out of
the way (one attribute test) when no trace is active.

The guarantee sought is conservative: a value reaching code that we cannot
follow is *pinned*, i.e. the execution is only declared unchanged for launch
instants at which that value would have been the same.
"""

from __future__ import annotations

import ast
import builtins
import collections
import contextvars
import functools
import hashlib
import importlib.machinery as machinery
import importlib.util
import itertools
import marshal
import math
import operator
import os
import sys
import types
from datetime import tzinfo
from typing import Any, Callable, Iterator

from .nodes import EVERY, LIN
from .trace import current, rt
from .values import (
    TRACKED, TDateTime, TFloat, TInt, TStr, contains, format_value, fstring, join, lift, lookup_key, percent, pin, plain,
    str_format, to_float, to_int, to_repr, to_round, to_sign, to_str,
)

VERSION = "10"

# --------------------------------------------------------------------------
# Runtime helpers
# --------------------------------------------------------------------------

_FunctionType, _MethodType = types.FunctionType, types.MethodType
_BuiltinType = types.BuiltinFunctionType


def _len(x: Any) -> Any:
    return lift(len, x, op="len") if type(x) is TStr else len(x)


_BASE_OF = {TInt: int, TFloat: float, TStr: str}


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
     "next", "abs", "min", "max", "sum", "any", "all", "sorted", "hash", "pow", "divmod", "vars", "dir",
     "__build_class__", "aiter", "anext")
} | {math.floor, math.ceil, math.trunc}
_CARRIER_MODULES = {
    "_operator", "_heapq", "_bisect", "_functools", "itertools", "_weakref", "_thread", "_contextvars",
    "_collections", "_abc", "gc", "sys", "_asyncio", "_queue", "_typing", "types", "atexit", "_signal",
    "_warnings", "_tracemalloc",
}
_CARRIER_TYPES = {
    list, dict, set, frozenset, tuple, enumerate, zip, map, filter, reversed, slice, object, property,
    staticmethod, classmethod, super, bool, types.MappingProxyType, collections.deque,
    collections.OrderedDict, collections.defaultdict, contextvars.ContextVar, functools.partial,
    types.GeneratorType, types.CoroutineType, types.SimpleNamespace, types.MethodType,
    itertools.chain, itertools.cycle, itertools.repeat, itertools.count, itertools.islice,
}
#: Python modules left as they are, but which hand their arguments to C code.
_PIN_MODULES = {
    "re", "random", "struct", "hashlib", "hmac", "base64", "binascii", "pickle", "decimal", "_pydecimal",
    "fractions", "statistics", "os", "posixpath", "ntpath", "genericpath", "pathlib", "subprocess",
    "tempfile", "socket", "codecs", "numpy", "pandas", "sqlite3", "secrets", "shutil", "glob", "fnmatch",
    "locale", "ssl", "io", "zlib", "gzip", "zipfile", "tarfile", "scipy", "ctypes",
}

_builtin_kind: dict[Any, Any] = {}
_function_kind: dict[Any, bool] = {}


def _watch(x: Any, depth: int = 0) -> None:
    """Pin every tracked value reachable from an argument of opaque code."""
    t = type(x)
    if t in TRACKED:
        if x._n is not None:
            pin(x, "passed to native code")
    elif depth < 5:
        if t is list or t is tuple or t is set or t is frozenset:
            for y in itertools.islice(x, 10_000):
                if type(y) not in _ATOMS:
                    _watch(y, depth + 1)
        elif t is dict:
            for k, y in itertools.islice(x.items(), 10_000):
                if type(k) not in _ATOMS:
                    _watch(k, depth + 1)
                if type(y) not in _ATOMS:
                    _watch(y, depth + 1)


_ATOMS = {int, str, float, bool, bytes, type(None)}


def _opaque(f: Callable) -> Callable:
    def call(*a: Any, **k: Any) -> Any:
        for x in a:
            if type(x) not in _ATOMS:
                _watch(x)
        for x in k.values():
            if type(x) not in _ATOMS:
                _watch(x)
        return f(*a, **k)
    return call


def _string_method(f: Any) -> Callable:
    name, me = f.__name__, f.__self__
    if name == "join":
        return lambda it: join(me, it)
    if name == "format":
        return lambda *a, **k: str_format(me, *a, **k)

    def call(*a: Any, **k: Any) -> Any:
        if k or any(type(x) is tuple for x in a):
            return _opaque(f)(*a, **k)
        if not any(type(x) in TRACKED for x in a):
            return f(*a)
        return lift(getattr(str, name), me, *a, op="." + name)
    return call


def _class_kind(c: type) -> bool:
    """True when calling the class ends in C code that reads its arguments."""
    if c in _CARRIER_TYPES or issubclass(c, BaseException):
        return False
    if c.__module__ in _CARRIER_MODULES:
        return False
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
        if type(f0) is not _FunctionType:
            return f
    elif t is _FunctionType:
        f0 = f
    elif issubclass(t, _BuiltinType):
        me = f.__self__
        if me is None or type(me) is types.ModuleType:
            kind = _builtin_kind.get(f)
            if kind is None:
                if f in SUMMARIES:
                    kind = SUMMARIES[f]
                elif f in _CARRIER_FUNCTIONS or f.__module__ in _CARRIER_MODULES:
                    kind = False
                else:
                    kind = _opaque(f)
                _builtin_kind[f] = kind
            return kind or f
        tm = type(me)
        if f.__name__ == "get" and isinstance(me, dict):
            return _dict_get(f)
        if tm in _CARRIER_TYPES:
            return f
        if tm is str:
            return _string_method(f)
        if tm is type or isinstance(me, type):
            return f if me in _CARRIER_TYPES else _opaque(f)
        if f.__name__ in ("utcoffset", "dst", "tzname") and isinstance(me, tzinfo):
            return _zone_method(f)
        for base in tm.__mro__:
            if base in _CARRIER_TYPES and base is not object:
                return f
        return _opaque(f)
    elif isinstance(f, type):
        kind = _builtin_kind.get(f)
        if kind is None:
            _follow(getattr(f, "__module__", None))
            kind = SUMMARIES.get(f) or (_opaque(f) if _class_kind(f) else False)
            _builtin_kind[f] = kind
        return kind or f
    elif t is functools.partial:
        inner = call_target(f.func)
        return f if inner is f.func else functools.partial(inner, *f.args, **f.keywords)
    elif t is _Descriptor or t is _Slot:  # str.upper, int.__add__, …
        return _unbound(f)
    else:
        kind = _instance_kind.get(t)
        if kind is None:  # instances of C classes: JSON encoders, regex scanners…
            kind = _instance_kind[t] = (isinstance(getattr(t, "__call__", None), _Slot) and t not in _CARRIER_TYPES
                                        and t.__module__ not in _CARRIER_MODULES | {"functools", "operator"})
        return _opaque(f) if kind else f
    pinned = _function_kind.get(f0.__code__)
    if pinned is None:
        name = f0.__globals__.get("__name__", "")
        root = name.partition(".")[0] if isinstance(name, str) else ""
        _follow(name)
        pinned = _function_kind[f0.__code__] = root in _PIN_MODULES
    return _opaque(f) if pinned else f


_Descriptor, _Slot = types.MethodDescriptorType, types.WrapperDescriptorType
_instance_kind: dict[type, bool] = {}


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


def _follow(name: Any) -> None:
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


def left(x: Any) -> Any:
    """Left operand: ``float`` would swallow our integers silently."""
    if rt.live and type(x) is float:
        return TFloat(x)
    return x


def modulo(a: Any, b: Any) -> Any:
    if rt.live:
        t = type(a)
        if t is str or t is TStr:
            return percent(a, b)
        if t is float:
            a = TFloat(a)
    return a % b


def member(x: Any, box: Any) -> bool:
    if rt.live and (type(x) in TRACKED or type(box) in TRACKED):
        return contains(x, box)
    return x in box


def _in_place(op: Callable) -> Callable:
    def f(a: Any, b: Any) -> Any:
        return op(left(a), b)
    return f


HELPERS: dict[str, Callable] = {
    "__eph_f__": call_target, "__eph_i__": index, "__eph_l__": left, "__eph_m__": modulo,
    "__eph_in__": member, "__eph_s__": fstring,
    "__eph_add__": _in_place(operator.iadd), "__eph_sub__": _in_place(operator.isub),
    "__eph_mul__": _in_place(operator.imul), "__eph_div__": _in_place(operator.itruediv),
}

# --------------------------------------------------------------------------
# Transformer
# --------------------------------------------------------------------------

_UNTOUCHED_CALLS = {
    "super", "locals", "globals", "vars", "dir", "eval", "exec", "isinstance", "issubclass", "hasattr",
    "getattr", "setattr", "callable", "id", "iter", "next", "property", "staticmethod", "classmethod",
    "list", "dict", "set", "tuple", "frozenset", "enumerate", "zip", "map", "filter", "sorted", "min",
    "max", "sum", "any", "all", "breakpoint", "TypeVar", "NamedTuple", "TypedDict", "NewType",
    "__import__",  # callers look at the depth of its traceback
}
_AUG = {ast.Add: "__eph_add__", ast.Sub: "__eph_sub__", ast.Mult: "__eph_mul__", ast.Div: "__eph_div__"}
_ORDER = (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq)


def _constant(n: ast.AST, *kinds: type) -> bool:
    return isinstance(n, ast.Constant) and (not kinds or type(n.value) in kinds)


class Transformer(ast.NodeTransformer):
    def _call(self, name: str, args: list, at: ast.AST) -> ast.Call:
        fn = ast.copy_location(ast.Name(name, ast.Load()), at)
        return ast.copy_location(ast.Call(fn, args, []), at)

    # Annotations and patterns must stay literally as written.
    def visit_arg(self, node: ast.arg) -> ast.AST:
        return node

    def visit_AnnAssign(self, node: ast.AnnAssign) -> ast.AST:
        if node.value is not None:
            node.value = self.visit(node.value)
        return node

    def _function(self, node: Any) -> ast.AST:
        returns, node.returns = node.returns, None
        params = getattr(node, "type_params", None)
        if params:
            node.type_params = []
        self.generic_visit(node)
        node.returns = returns
        if params:
            node.type_params = params
        return node

    visit_FunctionDef = visit_AsyncFunctionDef = _function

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
        if not node.args and not node.keywords:
            return node
        f = node.func
        for k in node.keywords:  # sorted(…, key=str.lower): called from C
            if k.arg == "key" and not isinstance(k.value, (ast.Lambda, ast.Constant)):
                k.value = self._call("__eph_f__", [k.value], k.value)
        if isinstance(f, ast.Name) and f.id in ("map", "filter") and node.args \
                and not isinstance(node.args[0], (ast.Lambda, ast.Constant, ast.Starred)):
            node.args[0] = self._call("__eph_f__", [node.args[0]], node.args[0])
        if isinstance(f, ast.Name) and (f.id in _UNTOUCHED_CALLS or f.id.startswith("__eph_")):
            return node
        node.func = self._call("__eph_f__", [f], f)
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

    def _left(self, n: ast.expr) -> ast.expr:
        if _constant(n, int, str, bytes, bool, type(None), complex) or isinstance(
                n, (ast.JoinedStr, ast.List, ast.Dict, ast.Tuple, ast.Set, ast.Compare, ast.ListComp)):
            return n
        return self._call("__eph_l__", [n], n)

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.op, ast.Mod):
            if _constant(node.left, int, float, bytes):
                return node
            return self._call("__eph_m__", [node.left, node.right], node)
        if isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Pow)) \
                and not _constant(node.right):
            node.left = self._left(node.left)
        return node

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        self.generic_visit(node)
        if len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            out: ast.expr = self._call("__eph_in__", [node.left, node.comparators[0]], node)
            if isinstance(node.ops[0], ast.NotIn):
                out = ast.copy_location(ast.UnaryOp(ast.Not(), out), node)
            return out
        operands = [node.left, *node.comparators]
        for i, op in enumerate(node.ops):
            if isinstance(op, _ORDER) and not _constant(operands[i + 1]):
                operands[i] = self._left(operands[i])
        node.left, node.comparators = operands[0], operands[1:]
        return node

    def visit_AugAssign(self, node: ast.AugAssign) -> ast.AST:
        self.generic_visit(node)
        name = _AUG.get(type(node.op))
        if name is None or not isinstance(node.target, ast.Name) or _constant(node.value):
            return node
        cur = ast.copy_location(ast.Name(node.target.id, ast.Load()), node.target)
        return ast.copy_location(ast.Assign([node.target], self._call(name, [cur, node.value], node)), node)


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
    "calendar", "_strptime", "email", "http", "json", "csv", "sched", "imaplib", "xmlrpc", "wsgiref",
    "gettext", "uuid", "plistlib", "zoneinfo", "unittest", "doctest", "urllib", "html", "string",
    "textwrap", "configparser", "mailbox", "ftplib", "smtplib", "shelve", "netrc", "cgi",
}
NEVER = {
    "ephemerides", "_pytest", "pytest", "pluggy", "py", "coverage", "xdist", "execnet", "numpy", "scipy",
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
    if os.environ.get("EPHEMERIDES_NO_CACHE"):
        return None
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "ephemerides", f"{sys.implementation.cache_tag}-{VERSION}")


def compile_rewritten(source: bytes | str, path: str) -> types.CodeType:
    """Compile with the transformation; falls back to the original on failure."""
    data = source if isinstance(source, bytes) else source.encode("utf-8", "surrogatepass")
    folder, file = cache_dir(), None
    if folder:
        key = hashlib.sha256(path.encode() + b"\0" + data).hexdigest()[:32]
        file = os.path.join(folder, key)
        try:
            with open(file, "rb") as fh:
                return marshal.loads(fh.read())
        except (OSError, ValueError, EOFError, TypeError):
            pass
    try:
        code = compile(transform(ast.parse(source, path)), path, "exec", dont_inherit=True)
    except (RecursionError, ValueError, TypeError):
        return compile(source, path, "exec", dont_inherit=True)
    if file:
        try:
            os.makedirs(folder, exist_ok=True)  # type: ignore[arg-type]
            tmp = f"{file}.{os.getpid()}"
            with open(tmp, "wb") as fh:
                fh.write(marshal.dumps(code))
            os.replace(tmp, file)
        except OSError:
            pass
    return code


_original_get_code = machinery.SourceFileLoader.get_code


def _get_code(self: Any, fullname: str) -> Any:
    if not wanted(fullname):
        return _original_get_code(self, fullname)
    path = self.get_filename(fullname)
    if not path.endswith(".py"):
        return _original_get_code(self, fullname)
    _done.add(fullname)
    return compile_rewritten(self.get_data(path), path)


def install_helpers() -> None:
    for name, f in HELPERS.items():
        setattr(builtins, name, f)


def install_import_hook() -> None:
    """Rewrite every module imported from now on."""
    install_helpers()
    machinery.SourceFileLoader.get_code = _get_code  # type: ignore[method-assign]


# --------------------------------------------------------------------------
# Rewriting functions that already exist
# --------------------------------------------------------------------------

_done: set[str] = set()


def _codes(code: types.CodeType, out: dict) -> None:
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            out[(c.co_name, c.co_firstlineno, c.co_freevars)] = c
            _codes(c, out)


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


def instrument_module(module: types.ModuleType) -> bool:
    """Swap the bytecode of a loaded module's functions for a rewritten one."""
    name, path = module.__name__, getattr(module, "__file__", None)
    if name in _done:
        return True
    if not path or not path.endswith(".py"):
        return False
    try:
        with open(path, "rb") as fh:
            top = compile_rewritten(fh.read(), path)
    except (OSError, SyntaxError):
        return False
    install_helpers()
    _done.add(name)
    table: dict = {}
    _codes(top, table)
    for f in _functions(vars(module), name, set()):
        swap_code(f, table, path)
    return True


def swap_code(f: Any, table: dict, path: str) -> bool:
    old = f.__code__
    new = table.get((old.co_name, old.co_firstlineno, old.co_freevars))
    if new is None or old.co_filename != path or old.co_varnames[:old.co_argcount] != new.co_varnames[:new.co_argcount]:
        return False
    f.__code__ = new
    return True


def instrument_function(f: Any) -> bool:
    """Make sure ``f`` (and its module) follows time through f-strings and calls."""
    f = getattr(f, "func", f) if isinstance(f, functools.partial) else f
    f = getattr(f, "__func__", f)
    if not isinstance(f, _FunctionType) or "__eph_f__" in f.__code__.co_names:
        return isinstance(f, _FunctionType)
    mod = sys.modules.get(f.__module__)
    path = f.__code__.co_filename
    if not os.path.isfile(path):
        return False
    if mod is not None and getattr(mod, "__file__", None) == path:
        instrument_module(mod)
    if "__eph_f__" not in f.__code__.co_names:  # local function or decorated away
        try:
            with open(path, "rb") as fh:
                top = compile_rewritten(fh.read(), path)
        except (OSError, SyntaxError):
            return False
        install_helpers()
        table: dict = {}
        _codes(top, table)
        swap_code(f, table, path)
    return True


__all__ = ["install_import_hook", "instrument_function", "instrument_module", "transform", "current",
           "EVERY", "LIN", "plain", "importlib"]
