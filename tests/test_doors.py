"""Every way we could think of for a value to reach native code, or to leave.

``doors.py`` holds one small function per way.  Each is announced over several
days, then executed for real in a process that never loads ephemerides.
"""

from __future__ import annotations

import inspect
import os
import warnings
from datetime import datetime, timedelta, timezone

import doors
import oracle
import pytest

from ephemerides import timeline
from ephemerides.api import _us

START = datetime(2026, 12, 31, 7, 30, tzinfo=timezone.utc)
NAMES = [n for n, f in vars(doors).items()
         if inspect.isfunction(f) and f.__module__ == "doors" and n not in ("day", "text")]


@pytest.mark.parametrize("part", range(4))
def test_nothing_goes_through_unnoticed(part):
    wrong, refused, instants = [], [], [START + timedelta(days=d) for d in range(3)]
    for name in NAMES[part::4]:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                t = timeline(getattr(doors, name), START, START + timedelta(days=3))
            except ValueError as e:  # it says that it does not know: that is not a mistake
                refused.append((name, str(e)))
                continue
        periods = [t.at(x) for x in instants]
        announced = [f"raises {type(p.exception).__name__}" if p.exception else repr(p.value) for p in periods]
        real = oracle.replay(os.path.abspath(doors.__file__), name, [_us(x) for x in instants])
        if announced != real:
            wrong.append((name, announced, real))
    assert not wrong
    assert {name for name, _ in refused} <= {"sqlite_func"}, refused
