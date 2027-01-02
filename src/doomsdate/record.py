"""What a scanned process tells the scanner: observations, solved and packed."""

from __future__ import annotations

from time import monotonic, perf_counter

from .nodes import FAR, Local, Node
from .solver import Memo
from .spans import Spans
from .trace import Bucket, Folded

SOLVE_SECONDS = 60.0  # for one run; what is left unsolved is reported as such
COSTLY = 1000         # pieces above which a condition is solved after the others


class Recorder:
    """Solves the guards of a whole process over one window of absolute time.

    A solution is kept on the axis of the clock reading behind the guard, so
    that two tests asking "is it 2027 yet?" a second apart share it.
    """

    def __init__(self, lo: int, hi: int, launch: int):
        self.lo, self.hi, self.launch = lo, hi, launch
        self.deadline = monotonic() + SOLVE_SECONDS
        self.memo = Memo(lo, hi, deadline=self.deadline)
        self.sets: list[bytes] = []
        self._index: dict[int, tuple[int, int, Spans]] = {}

    def _store(self, sp: Spans) -> tuple[int, int]:
        """Index of a solution, and the length of its shortest interruption."""
        hit = self._index.get(id(sp))
        if hit is None:
            gap = min((b[0] - a[1] for a, b in zip(sp.pairs, sp.pairs[1:])), default=FAR)
            hit = self._index[id(sp)] = (len(self.sets), gap, sp)
            self.sets.append(sp.pack())
        return hit[0], hit[1]

    def solve(self, bucket: Bucket) -> tuple[Spans, list[dict]]:
        """Shifts reproducing every observation of the bucket, and their list."""
        whole = region = Spans._raw([(self.lo - self.launch, self.hi - self.launch)])
        out: list[tuple[int, dict]] = []
        groups: dict[int, list] = {}  # same solution, readings a moment apart

        def close() -> None:
            """What the conditions solved so far leave."""
            nonlocal region
            for sp, _, a, b in groups.values():
                region = region & sp.shift(-a)
                if a != b:
                    region = region & sp.shift(-b)
            groups.clear()

        length = self.hi - self.lo
        costs = [0.0 if isinstance(g, Folded) else g.cost(length) for g in bucket.guards]
        for i in sorted(range(len(costs)), key=lambda i: (costs[i] > COSTLY, i)):
            g = bucket.guards[i]
            if monotonic() > self.deadline:
                bucket.incomplete = "too many conditions to solve"
                break
            narrow = None
            if costs[i] > COSTLY and not self.memo.knows(g):
                close()
                share = region.measure() / length
                if share * costs[i] + 8 * len(region.pairs) < costs[i] / 6:
                    narrow = region
            if narrow is not None:  # nothing to know where another condition already fails
                Local.use(g.zone)
                sp, exact = self.memo.inside(g, 0, narrow, deadline=min(self.deadline, monotonic() + 1.0))
                origin = max(x.last for x in (g.a, g.b) if isinstance(x, Node))
                if not exact:
                    here = sp.at(0)
                    sp = Spans._raw([here] if here else [(0, 1)])
                else:
                    sp = sp | narrow.complement(*whole.pairs[0])
                sp = sp.shift(origin)
            elif isinstance(g, Folded):
                sp, exact = g.truth(self.lo - self.launch, self.hi - self.launch)
                origin = self.launch
                sp = sp.shift(origin)
            else:
                nodes = [x for x in (g.a, g.b) if isinstance(x, Node)]
                first, origin = min(x.first for x in nodes), max(x.last for x in nodes)
                # Readings a moment apart usually might as well be one: the
                # solution then serves every test that asks the same question.
                sp, exact = self.memo.held(g)
                here = sp.at(origin)
                if here is None or here[0] > first:
                    origin = first
                    sp, exact = self.memo.truth(g, origin)
                if not exact:  # local answer: only the stretch around this run is certain
                    here = sp.at(origin)
                    sp = Spans._raw([here] if here else [(origin, origin + 1)])
            index, gap = self._store(sp)
            group = groups.setdefault(index, [sp, gap, origin, origin])
            if max(group[3], origin) - min(group[2], origin) < group[1]:
                group[2], group[3] = min(group[2], origin), max(group[3], origin)
            else:
                region = region & sp.shift(-origin)
            out.append((i, {
                "op": g.op, "outcome": repr(g.outcome)[:80], "expr": g.expression()[:300],
                "frames": g.site.frames if g.site else (), "count": g.count, "truth": index,
                "origin": origin, "exact": exact,
                **({"ends": [x.expression()[:300] for x in g.ends]} if isinstance(g, Folded) else {}),
            }))
        Local.use(Local.zone)
        close()
        if bucket.incomplete:
            region = Spans._raw([(0, 1)])
        return region, [d for _, d in sorted(out, key=lambda p: p[0])]


def torn(rec: Recorder, bucket: Bucket, start: int, budget: list[float]) -> list[dict]:
    """Conditions that change if the date does while the test runs (or since its file was loaded)."""
    out = []
    for g in bucket.guards:
        if budget[0] <= 0:
            break
        if isinstance(g, Folded):
            continue
        begin = perf_counter()
        tears, length = rec.memo.torn(g)
        budget[0] -= perf_counter() - begin
        out += [{"at": at[0], "count": len(at), "length": length, "before": a - start, "after": b - start,
                 "expr": g.expression()[:300], "frames": g.site.frames if g.site else ()} for a, b, at in tears]
    Local.use(Local.zone)
    out.sort(key=lambda d: (d["before"] - d["after"]) * d["count"] / d["length"])
    return out[:3]


def leaks(bucket: Bucket) -> list[dict]:
    """Places where the time went, at full resolution, into opaque code."""
    return [{"frames": site.frames, "what": what[:200], "count": n}
            for site, what, n in bucket.volatile.values()]
