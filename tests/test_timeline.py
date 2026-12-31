"""The computed future of ordinary functions, against real executions."""

from __future__ import annotations

import inspect
import os
import random
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone

import oracle
import pytest
import subjects

from ephemerides import timeline
from ephemerides.api import _us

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
