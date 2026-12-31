"""The computed future of functions that use third-party packages, checked.

Each function of ``library_functions.py`` is tabulated over two years, then
executed for real, in a process that never loads ephemerides, at both ends of
every period and at random instants.

    pip install arrow babel croniter holidays humanize pyjwt python-dateutil time-machine
    python bench/libraries.py [name …]

``--unseen`` takes ``unseen_functions.py`` instead: packages that were first
tried once everything else was finished.

    pip install astral django isodate pendulum timeago whenever workalendar

``--third`` takes ``third_functions.py``: yet other packages, tried last.

    pip install apscheduler authlib cachetools celery convertdate cronsim dateparser delorean ephem feedgen \\
        fiscalyear hijridate icalendar itsdangerous jdatetime jinja2 lunardate marshmallow moment parsedatetime \\
        persiantools pycron pytz recurring-ical-events schedule suntime tempora tenacity
"""

from __future__ import annotations

import importlib
import inspect
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "src"), os.path.join(HERE, "..", "tests"), HERE]
os.environ["EPHEMERIDES_STRICT"] = "1"

import oracle  # noqa: E402

from ephemerides import timeline, until  # noqa: E402
from ephemerides.api import _us  # noqa: E402

UNSEEN = "--unseen" in sys.argv
THIRD = "--third" in sys.argv
library_functions = importlib.import_module(
    "unseen_functions" if UNSEEN else "third_functions" if THIRD else "library_functions")

START = datetime(2026, 12, 31, 7, 30, tzinfo=timezone.utc)
DAYS = {"croniter_next_run": 120}  # two years otherwise
STEPS = {"arrow_humanize": datetime(2028, 1, 1, tzinfo=timezone.utc)}  # to the second: see ``steps``


def steps(name: str, target: datetime) -> tuple[int, int, list[tuple[int, str, str]]]:
    """A countdown changes too often for a table: check ``until`` at chosen instants.

    The answer must hold up to the last microsecond of the announced interval.
    Also counted: ends where the answer does change; at the others the function
    takes another path to the same answer.
    """
    rng, points, claims = random.Random(name), [], []
    for _ in range(60):
        at = target + timedelta(seconds=rng.choice((-1, 1)) * 10 ** rng.uniform(0, 7.8))
        r = until(getattr(library_functions, name), _at=at)
        if r.valid_until is not None and r.exact:
            points += [_us(r.computed_at), _us(r.valid_until) - 1, _us(r.valid_until)]
            claims += [repr(r.value)] * 3
    real = oracle.replay(library_functions.__file__, name, points)
    different = [i for i, (a, b) in enumerate(zip(claims, real)) if a != b]
    wrong = [(points[i], claims[i], real[i]) for i in different if i % 3 != 2]
    return sum(i % 3 == 2 for i in different), len(points) // 3 * 2, wrong


def main() -> int:
    names = [a for a in sys.argv[1:] if not a.startswith("--")] or [n for n, f in vars(library_functions).items()
                             if inspect.isfunction(f) and f.__module__ == library_functions.__name__]
    bad = 0
    print(f"{'function':30} {'periods':>7} {'runs':>5} {'seconds':>8} {'checked':>8} {'wrong':>6}  complete")
    for name in names:
        begin = time.perf_counter()
        if name in STEPS:
            n, checked, wrong = steps(name, STEPS[name])
            bad += len(wrong)
            print(f"{name:30} {'':7} {60:5} {time.perf_counter() - begin:8.2f} {checked:8} {len(wrong):6}  "
                  f"(calls of until; the answer changes at {n} of the {checked // 2} announced ends)", flush=True)
            for x, a, b in wrong[:3]:
                print(f"      {datetime.fromtimestamp(x / 1e6, timezone.utc)}  announced {a}, really {b}")
            continue
        try:
            t = timeline(getattr(library_functions, name), START, START + timedelta(days=DAYS.get(name, 730)),
                         max_seconds=10 if UNSEEN or THIRD else 60)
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
