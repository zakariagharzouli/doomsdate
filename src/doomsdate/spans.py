"""Sets of integers represented as sorted, disjoint, half-open intervals.

The integers are microseconds on some time axis.  Every set the solver
manipulates ("all the launch instants for which this branch goes the same
way") is a :class:`Spans`.
"""

from __future__ import annotations

from array import array
from bisect import bisect_right
from typing import Iterable, Iterator, Tuple

Pair = Tuple[int, int]


class Spans:
    __slots__ = ("pairs",)

    def __init__(self, pairs: Iterable[Pair] = ()):  # normalises its input
        out: list[Pair] = []
        for lo, hi in sorted((lo, hi) for lo, hi in pairs if hi > lo):
            if out and lo <= out[-1][1]:
                if hi > out[-1][1]:
                    out[-1] = (out[-1][0], hi)
            else:
                out.append((lo, hi))
        self.pairs = out

    @classmethod
    def _raw(cls, pairs: list[Pair]) -> "Spans":
        self = object.__new__(cls)
        self.pairs = pairs
        return self

    def __iter__(self) -> Iterator[Pair]:
        return iter(self.pairs)

    def __len__(self) -> int:
        return len(self.pairs)

    def __bool__(self) -> bool:
        return bool(self.pairs)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Spans) and self.pairs == other.pairs

    def __repr__(self) -> str:
        head = ", ".join(f"[{a}, {b})" for a, b in self.pairs[:4])
        more = "" if len(self.pairs) <= 4 else f", … {len(self.pairs)} intervals"
        return f"Spans({head}{more})"

    def __contains__(self, x: int) -> bool:
        return self.at(x) is not None

    def at(self, x: int) -> Pair | None:
        """The interval containing ``x``, if any."""
        i = bisect_right(self.pairs, x, key=lambda p: p[0]) - 1
        if i >= 0 and x < self.pairs[i][1]:
            return self.pairs[i]
        return None

    def __and__(self, other: "Spans") -> "Spans":
        a, b, out = self.pairs, other.pairs, []
        i = j = 0
        while i < len(a) and j < len(b):
            lo = a[i][0] if a[i][0] > b[j][0] else b[j][0]
            hi = a[i][1] if a[i][1] < b[j][1] else b[j][1]
            if lo < hi:
                out.append((lo, hi))
            if a[i][1] < b[j][1]:
                i += 1
            else:
                j += 1
        return Spans._raw(out)

    def __or__(self, other: "Spans") -> "Spans":
        a, b, out = self.pairs, other.pairs, []
        if not a or not b:
            return self if a else other
        i = j = 0
        lo, hi = min(a[0], b[0])
        while i < len(a) or j < len(b):
            if j >= len(b) or (i < len(a) and a[i] <= b[j]):
                p, q = a[i]
                i += 1
            else:
                p, q = b[j]
                j += 1
            if p <= hi:
                if q > hi:
                    hi = q
            else:
                out.append((lo, hi))
                lo, hi = p, q
        out.append((lo, hi))
        return Spans._raw(out)

    def __sub__(self, other: "Spans") -> "Spans":
        if not self.pairs:
            return self
        return self & other.complement(self.pairs[0][0], self.pairs[-1][1])

    def complement(self, lo: int, hi: int) -> "Spans":
        out, cur = [], lo
        for a, b in self.pairs:
            if b <= lo:
                continue
            if a >= hi:
                break
            if a > cur:
                out.append((cur, a))
            cur = max(cur, b)
        if cur < hi:
            out.append((cur, hi))
        return Spans._raw(out)

    def shift(self, d: int) -> "Spans":
        return Spans._raw([(a + d, b + d) for a, b in self.pairs])

    def pack(self) -> bytes:
        return array("q", [x for p in self.pairs for x in p]).tobytes()

    @classmethod
    def unpack(cls, data: bytes) -> "Spans":
        flat = array("q", data)
        return cls._raw(list(zip(flat[::2], flat[1::2])))

    def measure(self) -> int:
        return sum(b - a for a, b in self.pairs)

    def without_slivers(self, width: int) -> "Spans":
        """Drop the intervals shorter than ``width``."""
        return Spans._raw([p for p in self.pairs if p[1] - p[0] >= width])
