"""A small test suite with date bombs, scanned by ``test_scan.py``.

Not collected directly: its name does not start with ``test_``.  Instants are
those of a scan pretending to be made on 1 July 2026.
"""

import os
import sqlite3
import subprocess
import time
from datetime import date, datetime, timedelta

import pytest


def test_no_clock():
    assert 1 + 1 == 2


def test_always_right():
    text = datetime.now().strftime("%d %b %Y")
    assert datetime.strptime(text, "%d %b %Y").date() == date.today()


def test_coupon():
    assert datetime.now() < datetime(2031, 6, 1, 12)


def test_leap_day():
    t = date.today()
    assert t.replace(year=t.year + 1).year == t.year + 1


def test_sunday():
    assert date.today().weekday() != 6


def test_token():
    assert time.time() < 1893456000


def test_age():
    born, t = date(2000, 5, 17), date.today()
    assert t.year - born.year - ((t.month, t.day) < (born.month, born.day)) < 30


def test_tomorrow():
    d = date.today()
    assert date(d.year, d.month, d.day + 1) > d


@pytest.fixture(scope="module")
def deadline():
    return datetime.now() + timedelta(days=3)


def test_relative_deadline(deadline):
    assert deadline - datetime.now() > timedelta(days=2)


@pytest.fixture(scope="module")
def licence():
    return datetime.now().year < 2030


def test_licence(licence):
    assert licence


LOADED = datetime.now()


def test_import_time():
    assert LOADED.year < 2032


def test_sqlite():
    """The clock is read by C code: cannot be followed, only sampled."""
    assert sqlite3.connect(":memory:").execute("select date('now')").fetchone()[0] < "2033-01-01"


def test_subprocess():
    assert int(subprocess.check_output(["date", "+%Y"])) < 2034


def test_abroad():
    """The program changes its own time zone."""
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Asia/Tokyo"
    time.tzset()
    try:
        assert datetime.now() < datetime(2029, 1, 1)
    finally:
        os.environ["TZ"] = old or "UTC"
        time.tzset()


def test_disturbed():
    """Fails when it is observed: can only be tried, untouched."""
    assert type(time.time).__name__ == "builtin_function_or_method"
    assert time.time() < 1861920000  # 2029-01-01


def test_already_broken():
    assert date.today().year < 2026
