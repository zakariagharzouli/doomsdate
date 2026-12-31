"""The computed future of functions that use third-party packages, checked.

Each function of ``library_functions.py`` is tabulated over two years, then
executed for real, in a process that never loads ephemerides, at both ends of
every period and at random instants.

    pip install arrow babel croniter holidays humanize pyjwt python-dateutil time-machine
    python bench/libraries.py [name …]
"""

from __future__ import annotations

import inspect
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "src"), os.path.join(HERE, "..", "tests"), HERE]

import library_functions  # noqa: E402
import oracle  # noqa: E402

from ephemerides import timeline  # noqa: E402
from ephemerides.api import _us  # noqa: E402

START = datetime(2026, 12, 31, 7, 30, tzinfo=timezone.utc)
DAYS = {"croniter_next_run": 120}  # two years otherwise


def main() -> int:
    names = sys.argv[1:] or [n for n, f in vars(library_functions).items()
                             if inspect.isfunction(f) and f.__module__ == "library_functions"]
    bad = 0
    print(f"{'function':30} {'periods':>7} {'runs':>5} {'seconds':>8} {'checked':>8} {'wrong':>6}  complete")
    for name in names:
        begin = time.perf_counter()
        try:
            t = timeline(getattr(library_functions, name), START, START + timedelta(days=DAYS.get(name, 730)))
        except ValueError as e:
            print(f"{name:30} refused: {e}")
            continue
        took = time.perf_counter() - begin
        rng = random.Random(name)
        periods = t.periods if len(t) <= 150 else rng.sample(t.periods, 150)
        points, expected = [], []
        for p in periods:
            lo, hi = _us(p.start), _us(p.end)
            for x in {lo, hi - 1, rng.randrange(lo, hi)}:
                points.append(x)
                expected.append(f"raises {type(p.exception).__name__}" if p.exception else repr(p.value))
        real = oracle.replay(library_functions.__file__, name, points)
        wrong = [(x, a, b) for x, a, b in zip(points, expected, real) if a != b]
        bad += len(wrong)
        print(f"{name:30} {len(t):7} {t.runs:5} {took:8.2f} {len(points):8} {len(wrong):6}  {t.complete}", flush=True)
        for x, a, b in wrong[:3]:
            print(f"      {datetime.fromtimestamp(x / 1e6, timezone.utc)}  announced {a}, really {b}")
    return bad != 0


if __name__ == "__main__":
    sys.exit(main())
