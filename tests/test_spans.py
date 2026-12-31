"""Interval sets against plain Python sets."""

from __future__ import annotations

import random

from ephemerides.spans import Spans

N = 40


def some(rng: random.Random) -> tuple[Spans, set[int]]:
    pairs = [(a, a + rng.randrange(0, 9)) for a in rng.choices(range(N - 9), k=rng.randrange(6))]
    return Spans(pairs), {x for a, b in pairs for x in range(a, b)}


def as_set(s: Spans) -> set[int]:
    assert all(a < b for a, b in s) and all(p[1] < q[0] for p, q in zip(s.pairs, s.pairs[1:])), s
    return {x for a, b in s for x in range(a, b)}


def test_operations():
    rng = random.Random(5)
    for _ in range(3000):
        (a, x), (b, y) = some(rng), some(rng)
        assert as_set(a) == x
        assert as_set(a & b) == x & y
        assert as_set(a | b) == x | y
        assert as_set(a - b) == x - y
        assert as_set(a.complement(0, N)) == set(range(N)) - x
        assert as_set(a.shift(7)) == {v + 7 for v in x}
        assert a.measure() == len(x)
        assert Spans.unpack(a.pack()) == a
        for v in range(N):
            assert (v in a) == (v in x)
            found = a.at(v)
            assert (found is not None and found[0] <= v < found[1]) == (v in x)
