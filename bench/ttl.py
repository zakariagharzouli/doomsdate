"""``cached`` against caches with a declared lifetime, on the same functions.

One request per second during thirty days.  A fixed lifetime trades wrong
answers against recomputations; an entry of ``cached`` lives until the instant
computed for it.  The true answer at each second comes from the timeline, whose
correctness ``libraries.py`` checks against untouched executions.  "midnight"
is the careful practice: everything expires at the end of the server's day.

    python bench/ttl.py
"""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "src"), HERE]

import library_functions as lib  # noqa: E402

from ephemerides import cached, timeline, until  # noqa: E402

START = datetime(2026, 12, 20, 0, 0, 7, tzinfo=timezone.utc)
DAYS = 30
SECOND = timedelta(seconds=1)
NAMES = ["holidays_working_day", "croniter_next_run", "dateutil_renewal", "babel_date", "arrow_in_paris",
         "humanize_natural_day"]


def ttl_errors(changes: int, ttl: int, total: int) -> tuple[float, int]:
    """Seconds answered wrongly, and recomputations, with a fixed lifetime.

    The entry in use when the answer changes was made at any moment of the last
    ``ttl`` seconds: it goes on being served (ttl - 1) / 2 seconds on average.
    """
    return changes * (ttl - 1) / 2, -(-total // ttl)


def main() -> None:
    total = DAYS * 86400
    stop = START + timedelta(days=DAYS)
    print(f"{total} requests, one per second, from {START:%Y-%m-%d}\n")
    print(f"{'function':24} {'cache':>12} {'wrong answers':>14} {'computed':>9}")
    for name in NAMES:
        f = getattr(lib, name)
        t = timeline(f, START, stop)
        for ttl, label in ((60, "1 minute"), (3600, "1 hour"), (86400, "1 day")):
            wrong, runs = ttl_errors(len(t) - 1, ttl, total)
            print(f"{name:24} {label:>12} {wrong:14.0f} {runs:9}")
        day = timedelta(days=1)  # an entry that lives until midnight, server time
        late = timedelta()
        for p in t.periods[1:]:
            midnight = p.start.replace(hour=0, minute=0, second=0, microsecond=0)
            if p.start != midnight:
                late += midnight + day - p.start
        print(f"{name:24} {'midnight':>12} {late / SECOND:14.0f} {DAYS + 1:9}")
        at, runs = START, 0
        while at < stop:
            r = until(f, _at=at)
            value, runs = r.value, runs + 1
            end = r.valid_until or stop
            period = t.at(at)
            assert period.value == value and (end <= period.end or end >= stop), (name, at, end, period)
            at = START - (START - end) // SECOND * SECOND  # the next request
        print(f"{name:24} {'ephemerides':>12} {0:14} {runs:9}")

    print(f"\n{'function':24} {'plain call':>11} {'first until':>12} {'cached hit':>11}   (µs)")
    for name in NAMES:
        f = getattr(lib, name)
        until(f)

        def best(g, n: int) -> float:
            out = []
            for _ in range(5):
                b = time.perf_counter()
                for _ in range(n):
                    g()
                out.append((time.perf_counter() - b) / n * 1e6)
            return min(out)
        c = cached(f)
        c()
        print(f"{name:24} {best(f, 50):11.1f} {best(lambda: until(f), 5):12.1f} {best(c, 2000):11.2f}")


if __name__ == "__main__":
    main()
