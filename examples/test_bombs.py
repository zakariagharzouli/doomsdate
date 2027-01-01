"""Tests that pass today.  Until when?

    doomsdate scan --from 2026-07-01 -- python -m pytest -q examples/test_bombs.py

``--from`` pretends that it is that day; without it, the scan starts now.
"""

import time
from datetime import date, datetime, timedelta


def renew(day: date) -> date:
    """One more year of subscription."""
    return day.replace(year=day.year + 1)


def age(born: date) -> int:
    t = date.today()
    return t.year - born.year - ((t.month, t.day) < (born.month, born.day))


def test_no_date():
    assert sorted([3, 1, 2]) == [1, 2, 3]


def test_subscription():
    """The bug is in the program: it breaks on every 29 February."""
    assert renew(date.today()) > date.today()


def test_token():
    """A token that "never expires", written long ago."""
    assert time.time() < 1_900_000_000


def test_youth_discount():
    assert age(date(2002, 11, 3)) < 26


def test_reminder_within_three_days():
    """Right on any day: the tool has to see it, and say so."""
    assert datetime.now() + timedelta(days=3) - datetime.now() > timedelta(days=2)


def receipt() -> dict:
    day = date.today()
    time.sleep(0.01)  # printing
    return {"day": day}


def test_receipt():
    assert receipt()["day"] == date.today()
