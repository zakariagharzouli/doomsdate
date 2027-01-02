"""Where in the future does a branch keep going the same way?

A :class:`Guard` is one observation the program made of a time-dependent value:
a comparison, a truth test, or a value handed over to code we cannot follow.
``Guard.truth(lo, hi)`` is the set of shifts at which the observation would
have been identical.  The result is always *sound*: when the exact set is too
expensive, a smaller verified set is returned and ``exact`` is ``False``.
"""

from __future__ import annotations

import functools
import operator
import os
import warnings
from time import monotonic
from typing import Any, Callable

from .nodes import (
    DAY, EVERY, FAR, HOUR, LIN, STEP, Clock, Local, Node, Raised, Unkeyed, _constant_key, add_mono, beside, between, common_period, describe,
    mono_of, neg, num, rdate, rdelta, rtime, structural_key, union,
)
from .pace import frame, lean, peel, quiet
from .spans import Spans

LT = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
CMP = {**LT, "==": operator.eq, "!=": operator.ne}

_ORDERABLE = (int, float, str, rdate, rdelta, rtime)

ENUM_BUDGET = 60_000   # pieces enumerated for an exact answer
LOCAL_BUDGET = 1_500   # pieces explored around the run otherwise
TILE_BUDGET = 60_000   # repetitions of a periodic pattern (daily over 160 years)


def _after(sources: tuple, s: int) -> int:
    best = FAR
    for q in sources:
        n = q.after(s)
        if n < best:
            best = n
    return best


def _zero(a: Any, here: int) -> Any:
    """The value whose equality decides ``bool(a)``, for numbers and durations."""
    try:
        v = a.ev(here)
    except Exception:  # noqa: BLE001
        return None
    if isinstance(v, rdelta):
        return rdelta(0)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return 0
    return None


STRICT = bool(os.environ.get("DOOMSDATE_STRICT"))  # our own tests must see our own errors


def _one_still(a: Any, b: Any) -> Any:
    """How ``a - b`` moves when both move the same way: between two breaks of one, only the other does."""
    ways = []
    for still, moving, down in ((a, b, True), (b, a, False)):
        if isinstance(still, Node) and still.kind == STEP:
            m = mono_of(moving)
            mono = add_mono((0, still.src), neg(m) if down else m)
            if mono is not None:
                ways.append((sum(1 / q.grain for q in mono[1]), mono))
    return min(ways, key=lambda w: w[0])[1] if ways else None


def _or_nothing(solve: Callable) -> Callable:
    """An error in our computations must not reach the program: the result then promises nothing."""
    @functools.wraps(solve)
    def safely(self: "Guard", *args: Any, **kw: Any) -> tuple[Any, bool]:
        try:
            return solve(self, *args, **kw)
        except Exception as e:  # noqa: BLE001
            if STRICT:
                raise
            warnings.warn(f"doomsdate could not solve a condition and promises nothing ({type(e).__name__}: {e}); "
                          "please report it", RuntimeWarning, stacklevel=2)
            if solve.__name__ == "next_flip":
                return 0, False
            here = kw.get("here", args[2] if len(args) > 2 else 0)
            return Spans._raw([(here, here + 1)]), False
    return safely


class Guard:
    """An observation of a time-dependent value and its concrete outcome."""

    __slots__ = ("op", "a", "b", "kind", "slope", "src", "outcome", "site", "count", "cause", "zone", "_frames")

    #: ``op`` is a comparison, or
    #: ``"pin"``     the value was seen by code we cannot follow,
    #: ``"bool"``    its truth was tested,
    #: ``"ok"``      the operation did not raise,
    #: ``"raises"``  the operation raised an exception of type ``b``.

    def __init__(self, op: str, a: Any, b: Any, outcome: Any, site: Any, cause: str = ""):
        self.op, self.a, self.b, self.outcome, self.site = op, a, b, outcome, site
        self.count, self.cause = 1, cause
        self._frames: Any = None
        self.zone = Local.active
        self.src = union((a, b))
        ka = a.kind if isinstance(a, Node) else STEP
        kb = b.kind if isinstance(b, Node) else STEP
        self.kind = max(ka, kb)
        sa = a.slope if ka == LIN else 0
        sb = b.slope if kb == LIN else 0
        self.slope = None if sa is None or sb is None else sa - sb

    # -- evaluation ---------------------------------------------------------

    def ev(self, s: int) -> Any:
        """The outcome this observation would have had at shift ``s``."""
        try:
            a = self.a.ev(s) if isinstance(self.a, Node) else self.a
            if self.op == "ok":
                return True
            if self.op == "raises":
                return False
            if self.op == "pin":
                return a
            if self.op == "bool":
                return bool(a)
            b = self.b.ev(s) if isinstance(self.b, Node) else self.b
            return CMP[self.op](a, b)
        except Exception as e:  # noqa: BLE001
            if self.op == "raises":
                return type(e) is self.b
            return Raised(e)

    def holds(self, s: int) -> bool:
        v = self.ev(s)
        w = self.outcome
        return type(v) is type(w) and (v == w or (v != v and w != w))

    @property
    def is_duration(self) -> bool:
        """True when the observation cannot depend on the launch instant."""
        return not self.src and (self.kind == STEP or self.slope == 0)

    @property
    def grain(self) -> int:
        return min((q.grain for q in self.src), default=FAR)

    def cost(self, length: int) -> float:
        """Rough number of pieces to look at to solve this over ``length``."""
        if self.is_duration:
            return 0.0
        period, outer = self._cycle()
        if period:
            return sum(min(period, length) / q.grain for q in self.src) * (1 + sum(length / q.grain for q in outer))
        return sum(length / q.grain for q in self.src)

    def _cycle(self, here: int = 0) -> tuple[int | None, tuple]:
        """After how long the values compared come back, and until which breaks they do."""
        period, outer = common_period([x for x in (self.a, self.b) if isinstance(x, Node)])
        if period is None and self.op in CMP:
            together = beside(self.a, self.b, here)
            if together is not None:
                return DAY, together
        return period, outer

    # -- reduction to conditions that flip at most once between resets --------

    def _plan(self, here: int = 0) -> tuple[tuple["Guard", ...], bool, tuple]:
        """``(orders, negate, resets)``.

        Between two breaks of ``resets`` each of ``orders`` flips at most once;
        the guard holds where all of them hold (or, if ``negate``, where not
        all of them do).  When no order structure is known, ``orders`` is the
        guard itself and ``resets`` are all its breaks.
        """
        g = self
        if self.op == "pin" and isinstance(self.outcome, _ORDERABLE):
            g = Guard("==", self.a, self.outcome, True, self.site)
        elif self.op == "bool":
            zero = _zero(self.a, here)
            if zero is not None:
                g = Guard("!=", self.a, zero, self.outcome, self.site)
        if g.op in CMP:
            mono = add_mono(mono_of(g.a), neg(mono_of(g.b))) or _one_still(g.a, g.b)
            if mono is not None and (mono[0] == 0) <= (g.kind == STEP or g.slope == 0):
                if g.op in LT:
                    return (g,), False, mono[1]
                if mono[0] == 0:
                    return (g,), False, mono[1]
                orders = []
                for op in ("<", ">"):
                    h = Guard(op, g.a, g.b, False, self.site)
                    if isinstance(h.ev(here), Raised):
                        return (g,), False, self.src
                    orders.append(h)
                return tuple(orders), (g.op == "==") != bool(g.outcome), mono[1]
        return (self,), False, self.src

    def _estimate(self, lo: int, hi: int, ref: bool) -> int | None:
        """Locate the flip from the slope; ``None`` if that does not work out."""
        k = self.slope
        if not k:
            return None
        try:
            va = self.a.ev(lo) if isinstance(self.a, Node) else self.a
            vb = self.b.ev(lo) if isinstance(self.b, Node) else self.b
            est = lo + int((num(vb) - num(va)) / k)
        except Exception:  # noqa: BLE001
            return None
        for t in (est, est + 1, est - 1, est + 2):
            if lo < t <= hi and self.holds(t) != ref and self.holds(t - 1) == ref:
                return t
        return None

    def _single(self, lo: int, hi: int) -> list[tuple[int, int]]:
        """Truth over ``[lo, hi)`` knowing there is at most one flip inside."""
        a, b = self.holds(lo), self.holds(hi - 1)
        if a and b:
            return [(lo, hi)]
        if not a and not b:
            return []
        cut = self._estimate(lo, hi - 1, a)
        if cut is None:
            x, cut = lo, hi - 1
            while cut - x > 1:
                m = (x + cut) // 2
                if self.holds(m) == a:
                    x = m
                else:
                    cut = m
        return [(lo, cut)] if a else [(cut, hi)]

    def _piece(self, plan: tuple, p: int, q: int, here: int = 0) -> list[tuple[int, int]]:
        """Truth over ``[p, q)``, a range free of resets."""
        orders, negate, _ = plan
        if len(orders) == 1:
            g = orders[0]
            if g.op in LT:
                return g._single(p, q)
            if g.kind == STEP or g.slope == 0:
                return [(p, q)] if g.holds(p) else []
            if g.op in ("ok", "raises"):
                return [(p, q)] if g.holds(p) and g.holds(q - 1) else []
            return [(here, here + 1)] if p <= here < q else []  # moving value: true here only
        both = Spans._raw(orders[0]._single(p, q)) & Spans._raw(orders[1]._single(p, q))
        return (both.complement(p, q) if negate else both).pairs

    def _quiet(self, plan: tuple, s: int, limit: int) -> int:
        """Up to which shift nothing can change, given how fast the values move on the whole."""
        if self._frames is None:
            self._frames = []
            for g in plan[0]:
                try:
                    a, b, op = peel(g.op, g.a, g.b) if g.op in LT else (g.a, g.b, g.op)
                    f = frame(a, b) if g.op in CMP else None  # where the order is certain, so is the difference
                except Exception:  # noqa: BLE001 - outside the range of dates
                    f = None
                if f is None:
                    self._frames = []
                    break
                self._frames.append((a, b, lean(op, a, b), f))
        if not self._frames:
            return s
        try:
            far = min([quiet(a, b, e, f, s, limit) for a, b, e, f in self._frames])
            if far - s < DAY and min([q.grain for q in plan[2]], default=FAR) < HOUR:  # a closer look
                near = [(a, b, e, frame(a, b, s)) for a, b, e, _ in self._frames]
                if all([f for *_, f in near]):
                    far = max(far, min([quiet(a, b, e, f, s, limit, s) for a, b, e, f in near]))
            return far
        except Exception:  # noqa: BLE001
            return s

    # -- solving ------------------------------------------------------------

    @_or_nothing
    def truth(self, lo: int, hi: int, here: int = 0, *, deadline: float | None = None) -> tuple[Spans, bool]:
        """Shifts in ``[lo, hi)`` with the same outcome, and exactness.

        ``here`` is the shift of the execution that made the observation.
        """
        if deadline is not None and monotonic() >= deadline:
            return Spans(), False
        if self.is_duration:
            return Spans._raw([(lo, hi)]), True
        plan = self._plan(here)
        resets = plan[2]
        if not resets:
            return Spans(self._piece(plan, lo, hi, here)), True
        periodic = self._periodic(plan, lo, hi, here, deadline)
        if periodic is not None:
            return periodic, True
        few = sum((hi - lo) / q.grain for q in resets) <= ENUM_BUDGET
        if few or self._quiet(plan, here, hi) > here:
            out: list[tuple[int, int]] = []
            p, left = lo, ENUM_BUDGET * 5 // 4 if few else LOCAL_BUDGET
            while p < hi and left:
                if deadline is not None and monotonic() >= deadline:
                    return Spans(out), False
                q = min(_after(resets, p), hi)
                far = self._quiet(plan, p, hi)
                if far > q:
                    q = far
                    if self.holds(p):
                        out.append((p, q))
                else:
                    out += self._piece(plan, p, q, here)
                p, left = q, left - 1
            if p >= hi:
                return Spans(out), True
        if EVERY in resets:  # may change at every instant: only this one is certain
            return Spans._raw([(here, here + 1)]), False
        out, p = [], here
        for _ in range(LOCAL_BUDGET):  # only the neighbourhood of the run
            if p >= hi or (deadline is not None and monotonic() >= deadline):
                break
            q = min(_after(resets, p), hi)
            piece = self._piece(plan, p, q, here)
            out += piece
            if piece != [(p, q)]:
                break
            p = q
        return Spans(out) & Spans._raw([(max(lo, here), hi)]), False

    def _periodic(self, plan: tuple, lo: int, hi: int, here: int, deadline: float | None = None) -> Spans | None:
        """Solve one period, then tile it between two offset changes."""
        period, outer = self._cycle(here)
        if period is None or (hi - lo) / period > TILE_BUDGET \
                or sum(min(period, hi - lo) / q.grain for q in plan[2]) > ENUM_BUDGET:
            return None
        out: list[tuple[int, int]] = []
        p = lo
        while p < hi:
            q = min(_after(outer, p), hi)
            pattern: list[tuple[int, int]] = []
            x, end = p, min(p + period, q)
            while x < end:
                if deadline is not None and monotonic() >= deadline:
                    return None
                y = min(_after(plan[2], x), end)
                pattern += self._piece(plan, x, y, here)
                x = y
            pattern = Spans(pattern).pairs
            if pattern == [(p, end)]:
                out.append((p, q))
            elif len(out) + len(pattern) * ((q - p) / period) > 5 * TILE_BUDGET:
                return None
            else:
                for base in range(0, q - p, period):
                    if deadline is not None and monotonic() >= deadline:
                        return None
                    for a, b in pattern:
                        if a + base >= q:
                            break
                        out.append((a + base, min(b + base, q)))
            p = q
        return Spans(out)

    @_or_nothing
    def next_flip(self, limit: int) -> tuple[int, bool]:
        """First shift ``> 0`` with another outcome (or ``limit``) and exactness."""
        if self.is_duration:
            return limit, True
        plan = self._plan()
        if EVERY in plan[2]:
            return 0, False
        p, left = 0, ENUM_BUDGET
        while p < limit and left:
            q = min(_after(plan[2], p), limit)
            far = self._quiet(plan, p, limit)
            if far > q and self.holds(p):
                p, left = far, left - 1
                continue
            piece = self._piece(plan, p, q)
            if piece != [(p, q)]:
                return (piece[0][1] if piece and piece[0][0] == p else p), True
            p, left = q, left - 1
        return p, p >= limit

    # -- presentation -------------------------------------------------------

    def expression(self) -> str:
        if self.op in CMP:
            return f"{describe(self.a)} {self.op} {describe(self.b)}"
        if self.op == "pin":
            return describe(self.a)
        if self.op == "bool":
            return f"bool({describe(self.a)})"
        if self.op == "raises":
            return f"{describe(self.a)} raises {self.b.__name__}"
        return describe(self.a)

    def __repr__(self) -> str:
        return f"<Guard {self.expression()} → {self.outcome!r} at {self.site}>"


def _readings(g: Guard) -> list[int]:
    """Instants of the clock readings behind an observation, in order."""
    todo, seen, out = [x for x in (g.a, g.b) if isinstance(x, Node)], set(), set()
    if min(x.first for x in todo) == max(x.last for x in todo):
        return []
    while todo:
        x = todo.pop()
        if id(x) in seen:
            continue
        seen.add(id(x))
        if isinstance(x, Clock):
            out.add(x.base)
        else:
            todo += [a for a in x.args if isinstance(a, Node)]
    return sorted(out)


class Memo:
    """Solutions shared by runs whose clock is held still.

    All readings of such a run return the launch instant, so an observation is
    a function of that instant alone and needs solving once for all runs.  For
    values that take many different values (a formatted date…) the whole
    ``value → instants`` table is built in one sweep.
    """

    def __init__(self, lo: int, hi: int, *, deadline: float | None = None):
        self.deadline = deadline
        self.lo, self.hi = lo, hi  # absolute window
        self.solved: dict[Any, tuple[Spans, bool]] = {}
        self.tables: dict[Any, dict[Any, Spans] | None] = {}
        self.parts: dict[Any, int] = {}
        self.tears: dict[Any, tuple[dict[int, list[int]], int]] = {}

    def truth(self, g: Guard, launch: int, wanted: Spans | None = None) -> tuple[Spans, bool]:
        """Like ``g.truth`` over the window, but on the absolute time axis.

        The answer only has to be right inside ``wanted``.
        """
        lo, hi = self.lo - launch, self.hi - launch
        Local.use(g.zone)
        try:
            key = (g.zone, g.op, structural_key(g.a, launch, self.parts), structural_key(g.b, launch, self.parts))
            out = _constant_key(g.outcome)
            hash((key, out))
        except (Unkeyed, TypeError):
            sp, exact = g.truth(lo, hi, deadline=self.deadline)
            return sp.shift(launch), exact
        hit = self.solved.get((key, out))
        if hit is not None:
            return hit
        if wanted is not None and key not in self.tables:
            work = sum(1 / q.grain for q in g.src)
            narrow = wanted.measure() * work + 8 * len(wanted.pairs)
            if (hi - lo) * work > 500 and narrow < min((hi - lo) * work / 6, 2 * ENUM_BUDGET):
                return self.inside(g, launch, wanted, deadline=self.deadline)
        if g.op == "pin":
            if key not in self.tables:
                self.tables[key] = self._table(g, lo, hi, launch)
            table = self.tables[key]
            if table is not None and out in table:
                return table[out], True
        sp, exact = g.truth(lo, hi, deadline=self.deadline)
        res = (sp.shift(launch), exact)
        if exact:  # otherwise the answer is local to this very run
            self.solved[key, out] = res
        return res

    @staticmethod
    def inside(g: Guard, launch: int, wanted: Spans, *, deadline: float | None = None) -> tuple[Spans, bool]:
        """Solve a fine-grained condition only where the others allow it."""
        out: list[tuple[int, int]] = []
        exact = True
        home = wanted.at(launch)
        for a, b in ([home] if home else []) + [p for p in wanted.pairs if p != home]:
            if deadline is not None and monotonic() >= deadline:
                return Spans(out) & wanted, False
            sp, exact = g.truth(a - launch, b - launch, deadline=deadline)
            out += sp.shift(launch).pairs
            if not exact:  # too many pieces: only the one around ``launch`` will be used
                break
        return Spans(out) & wanted, exact

    def knows(self, g: Guard) -> bool:
        """Whether ``held`` has the answer at hand."""
        Clock.held = True
        try:
            key = (g.zone, g.op, structural_key(g.a, 0, self.parts), structural_key(g.b, 0, self.parts))
            return key in self.tables or (key, _constant_key(g.outcome)) in self.solved
        except (Unkeyed, TypeError):
            return False
        finally:
            Clock.held = False

    def held(self, g: Guard) -> tuple[Spans, bool]:
        """Same thing, taking all the readings behind ``g`` for a single one."""
        last = max(x.last for x in (g.a, g.b) if isinstance(x, Node))
        Local.use(g.zone)
        Clock.held = True
        try:
            key = (g.zone, g.op, structural_key(g.a, 0, self.parts), structural_key(g.b, 0, self.parts))
            out = _constant_key(g.outcome)
            hash((key, out))
            hit = self.solved.get((key, out))
            if hit is None and g.op == "pin":
                if key not in self.tables:
                    self.tables[key] = self._table(g, self.lo, self.hi, 0)
                table = self.tables[key]
                if table is not None and out in table:
                    return table[out], True
            if hit is None:
                hit = g.truth(self.lo, self.hi, last, deadline=self.deadline)
                if hit[1]:
                    self.solved[key, out] = hit
            return hit
        except (Unkeyed, TypeError):
            return g.truth(self.lo, self.hi, last, deadline=self.deadline)
        finally:
            Clock.held = False

    def torn(self, g: Guard, most: int = 800) -> tuple[list[tuple[int, int, list[int]]], int]:
        """Instants that change the outcome when they fall between two readings of the clock.

        Solutions take the readings behind ``g`` for a single one.  Here are the
        exceptions: ``(reading before, reading after, instants)`` and the length
        of time looked at, from the start of the window.
        """
        bases = _readings(g)
        if len(bases) < 2 or not g.src or EVERY in g.src:
            return [], 0
        Local.use(g.zone)
        Clock.held, Clock.ranks = True, {b: i for i, b in enumerate(bases)}
        try:
            key = (g.zone, g.op, structural_key(g.a, 0, self.parts), structural_key(g.b, 0, self.parts),
                   _constant_key(g.outcome))
            hit = self.tears.get(key)
            if hit is None:
                found: dict[int, list[int]] = {}
                cuts = range(1, len(bases), max(1, len(bases) // 8))
                p = self.lo
                for _ in range(most):
                    q = _after(g.src, p)
                    if q >= self.hi:
                        p = self.hi
                        break
                    if g.holds(q - 1) and g.holds(q):
                        for i in cuts:
                            if not g.holds(between(q, i)):
                                found.setdefault(i, []).append(q)
                    p = q
                hit = self.tears[key] = (found, p - self.lo)
            return [(bases[i - 1], bases[i], at) for i, at in hit[0].items()], hit[1]
        except (Unkeyed, TypeError):
            return [], 0
        finally:
            Clock.held, Clock.ranks = False, None

    def _table(self, *what: Any) -> dict[Any, Spans] | None:
        try:
            return self._tabulate(*what)
        except Exception:  # noqa: BLE001 - each value will be solved alone
            if STRICT:
                raise
            return None

    def _tabulate(self, g: Guard, lo: int, hi: int, launch: int) -> dict[Any, Spans] | None:
        resets = g.src
        if g.kind != STEP or sum((hi - lo) / q.grain for q in resets) > ENUM_BUDGET:
            return None
        parts: dict[Any, list[tuple[int, int]]] = {}
        p, left = lo, ENUM_BUDGET * 5 // 4
        while p < hi and left:
            if self.deadline is not None and monotonic() >= self.deadline:
                return None
            q = min(_after(resets, p), hi)
            v = g.ev(p)
            if not isinstance(v, Raised):
                try:
                    parts.setdefault(_constant_key(v), []).append((p + launch, q + launch))
                except (Unkeyed, TypeError):
                    return None
            p, left = q, left - 1
        return {k: Spans(v) for k, v in parts.items()} if p >= hi else None


Evaluator = Callable[[int], Any]
