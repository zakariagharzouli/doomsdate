"""The computed future of ordinary functions, against real executions."""

from __future__ import annotations

import inspect
import linecache
import os
import random
import time
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone

import oracle
import pytest
import subjects

from ephemerides import timeline, until
from ephemerides.api import _us
from ephemerides.solver import CMP

UTC = timezone.utc
START = datetime(2026, 12, 31, 7, 30, tzinfo=UTC)
FUNCTIONS = [n for n, f in vars(subjects).items()
             if inspect.isfunction(f) and f.__module__ == "subjects" and not n.startswith("_")]


@pytest.mark.parametrize("name", FUNCTIONS)
def test_whole_future_matches_reality(name, zone="UTC"):
    days = {"next_quarter_hour": 120}.get(name, 6 * 365)  # solved minute by minute
    t = timeline(getattr(subjects, name), START, START + timedelta(days=days))
    assert t.complete
    assert t.periods[0].start == t.start and t.periods[-1].end == t.end
    assert all(a.end == b.start for a, b in zip(t.periods, t.periods[1:]))

    rng = random.Random(name)
    periods = t.periods if len(t) <= 60 else [t.periods[0], *rng.sample(t.periods, 58), t.periods[-1]]
    points, expected = [], []
    for p in periods:
        lo, hi = _us(p.start), _us(p.end)
        for x in {lo, hi - 1, rng.randrange(lo, hi)}:
            points.append(x)
            expected.append(f"raises {type(p.exception).__name__}" if p.exception else repr(p.value))
    actual = oracle.replay(os.path.abspath(subjects.__file__), name, points, tz=zone)
    wrong = [(datetime.fromtimestamp(x / 1e6, UTC), a, b) for x, a, b in zip(points, expected, actual) if a != b]
    assert not wrong, wrong[:3]


@pytest.mark.parametrize("zone", ["Europe/Paris", "America/Havana", "Australia/Lord_Howe"])
@pytest.mark.parametrize("name", ["repeated_hour", "local_repeated_hour", "naive_paris_as_local", "missing_hour",
                                  "same_day_next_year", "shop_is_open"])
def test_other_local_zones(name, zone, tmp_path):
    """The machine's own zone, set before Python starts."""
    script = tmp_path / "check.py"
    script.write_text(textwrap.dedent(f"""
        import sys
        sys.path[:0] = {sys.path!r}
        import test_timeline
        test_timeline.test_whole_future_matches_reality({name!r}, zone={zone!r})
    """))
    p = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                       env={**os.environ, "TZ": zone}, timeout=100)
    assert p.returncode == 0, p.stderr[-1500:]


def test_one_run_per_behaviour_not_per_date():
    t = timeline(subjects.shop_is_open, START, START + timedelta(days=30 * 365))
    assert t.complete and len(t) > 15_000
    assert t.runs < 250  # 7 or so a year, because of the set built for each year


def test_leap_day_exceptions_are_periods_too():
    t = timeline(subjects.same_day_next_year, START, START + timedelta(days=10 * 365))
    bad = [p.start.date().isoformat() for p in t if p.exception]
    assert bad == ["2028-02-29", "2032-02-29", "2036-02-29"]


def test_lookup():
    t = timeline(subjects.price, START, START + timedelta(days=900))
    assert t.at(datetime(2028, 11, 25, tzinfo=UTC)).value == 79
    assert t.at(datetime(2025, 1, 1, tzinfo=UTC)) is None


def test_values_that_never_stand_still_are_flagged():
    def stamp():
        return str(datetime.now().timestamp())
    t = timeline(stamp, START, START + timedelta(days=1))
    assert [p.moving for p in t] == [True]


def test_time_leaking_into_opaque_code_is_refused():
    import hashlib

    def digest():
        return hashlib.sha256(str(datetime.now().timestamp()).encode()).hexdigest()[:4]
    with pytest.raises(ValueError, match="full resolution"):
        timeline(digest, START, START + timedelta(days=1))


def test_leaps_over_uneventful_years_land_exactly():
    """Thresholds on sums that go up and down: right, and found at once."""
    rng = random.Random(5)
    forms = [
        "d.days * 86400 + d.seconds", "(d.microseconds + (d.seconds + d.days * 24 * 3600) * 10**6) / 10**6",
        "int((d.seconds + d.days * 86400) / 3600)", "d.days * 24 + d.seconds // 3600", "int(d.total_seconds() / 60) // 60",
        "round(d.total_seconds() / 86400 / 7, 0)", "(d.days * 1440 + d.seconds // 60) / 30.44 / 1440",
        "-(d.days * 86400 + d.seconds) / 60", "d.days - d.seconds / 86400",
        "(n.date() - datetime(2024, 5, 1).date()).days * 24 + n.hour", "n.toordinal() * 24 + n.hour",
    ]
    began = time.monotonic()
    for i in range(400):
        form, op, at = rng.choice(forms), rng.choice(["<", "<=", ">", ">="]), START + timedelta(seconds=rng.random() * 1e8)
        space = {"datetime": datetime, "timedelta": timedelta, "timezone": timezone}
        text = (f"def value(n):\n    d = n - datetime(2024, 5, 1)\n    return {form}\n"
                "def f():\n    return value(datetime.now(timezone.utc).replace(tzinfo=None)) OP LIMIT\n")
        exec(text.split("def f()")[0], space)
        value = space["value"]
        far = at + timedelta(seconds=rng.choice([1, 1e3, 1e5, 1e7, 1e8]) * rng.random())
        limit = value(far.replace(tzinfo=None)) + rng.choice([0, 0, 0.5, 1, -1])
        file = f"<leap {i}>"
        source = text.replace("OP LIMIT", f"{op} {limit!r}")
        linecache.cache[file] = (len(source), None, source.splitlines(True), file)
        exec(compile(source, file, "exec"), space)
        r = until(space["f"], _at=at)

        def holds(t):
            return CMP[op](value(t.astimezone(UTC).replace(tzinfo=None)), limit)

        assert r.exact and r.value == holds(at), (form, op, limit)
        end = r.valid_until or at + timedelta(days=36500)
        assert r.valid_until is None or holds(end) != r.value, (form, op, limit, at, end)
        for _ in range(60):
            t = at + (end - at) * (1 - rng.random() ** 4)
            assert t >= end or holds(t) == r.value, (form, op, limit, at, end, t)
    assert time.monotonic() - began < 60
