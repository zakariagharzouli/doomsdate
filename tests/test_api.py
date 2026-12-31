"""``until``, ``cached``, ``changes``, and living next to other clock tools."""

from __future__ import annotations

import copy
import json
import os
import pickle
import subprocess
import sys
import textwrap
import threading
import time
from datetime import date, datetime, timedelta, timezone

import freezegun
import pytest
import time_machine

import ephemerides
from ephemerides import cached, changes, until

UTC = timezone.utc
FAR_DAY = datetime(2126, 6, 1, 12, tzinfo=UTC)


def test_until_gives_the_instant_and_the_line():
    def running():
        return datetime.now(UTC) < FAR_DAY
    f = until(running, _limit=timedelta(days=200 * 366))
    assert f.value is True and f.exact and not f.moving
    assert f.valid_until == FAR_DAY
    assert f.cause.line == running.__code__.co_firstlineno + 1 and f.cause.file == __file__
    assert "2126-06-01" in f.cause.expression


def test_until_without_clock_never_ends():
    f = until(lambda a, b: a + b, 2, 3)
    assert f.value == 5 and f.valid_until is None and f.exact and f.remaining is None


def test_until_today_ends_at_midnight():
    f = until(lambda: date.today().isoformat())
    end = f.valid_until.astimezone()
    assert (end.hour, end.minute, end.second, end.microsecond) == (0, 0, 0, 0)
    assert timedelta(0) < end - f.computed_at <= timedelta(hours=25)


def test_until_takes_the_earliest_condition():
    a, b = datetime(2101, 1, 1, tzinfo=UTC), datetime(2100, 1, 1, tzinfo=UTC)
    f = until(lambda: (datetime.now(UTC) < a, datetime.now(UTC) < b))
    # The second reading comes some µs after the first: so does its deadline.
    assert timedelta(0) <= b - f.valid_until < timedelta(seconds=1)


def test_untaken_branches_do_not_matter():
    def f():
        now = datetime.now(UTC)
        if now < FAR_DAY:
            return "early"
        return "day" if now.hour > 6 else "night"
    assert until(f, _limit=timedelta(days=200 * 366)).valid_until == FAR_DAY


def test_moving_results():
    f = until(time.time)
    assert f.moving and f.valid_until <= f.computed_at
    assert type(f.value) is float


def test_exceptions_are_results():
    def f():
        raise LookupError(date.today().year)
    r = until(f)
    assert isinstance(r.exception, LookupError)
    with pytest.raises(LookupError):
        r.result()


def test_results_are_ordinary_objects():
    def f():
        now = datetime.now()
        return {"y": now.year, "d": [now.date()], "t": (now.strftime("%Y"),)}
    v = until(f).value
    assert type(v["y"]) is int and type(v["d"][0]) is date and type(v["t"][0]) is str
    assert pickle.loads(pickle.dumps(v)) == copy.deepcopy(v) == v
    json.dumps(v["y"])


def test_cached_lives_as_long_as_it_is_true():
    calls = []

    @cached
    def label(prefix):
        calls.append(prefix)
        return prefix + date.today().isoformat()

    with time_machine.travel(datetime(2027, 3, 1, 12, tzinfo=UTC), tick=False) as t:
        # Under a fake clock nothing is foreseen, but values stay right.
        assert label("a").startswith("a2027-03-01")
        t.shift(timedelta(days=1))
        assert label("a").startswith("a2027-03-02")
    calls.clear()
    for _ in range(50):
        assert label("b") == "b" + date.today().isoformat()
    assert 1 <= len(calls) <= 2  # 2 when midnight strikes here
    label("c")
    assert set(calls) == {"b", "c"}


def test_cached_expires_at_the_right_moment():
    limit = time.time() + 0.4
    calls = []

    @cached
    def before():
        calls.append(1)
        return time.time() < limit

    seen = []
    while time.time() < limit + 0.2:
        t0 = time.time()
        v = before()
        t1 = time.time()
        if t1 < limit or t0 >= limit:  # not astride the limit
            seen.append(v == (t0 < limit))
    assert all(seen) and len(seen) > 1000
    assert len(calls) == 2


def test_cached_does_not_keep_exceptions():
    n = []

    @cached
    def f():
        n.append(1)
        raise ValueError
    for _ in range(3):
        with pytest.raises(ValueError):
            f()
    assert len(n) == 3


def test_cached_is_bounded():
    @cached(maxsize=4)
    def f(x):
        return x
    for i in range(50):
        f(i)
    assert f.cache_info()["size"] == 4


def test_changes_wakes_up_on_time():
    base = time.time()

    def step():
        return int((time.time() - base) / 0.2)
    got = []
    for f in changes(step):
        got.append((f.value, time.time() - base))
        if len(got) == 4:
            break
    assert [v for v, _ in got] == [0, 1, 2, 3]
    assert all(-0.001 <= t - 0.2 * v < 0.19 for v, t in got[1:])


def test_threads_have_their_own_trace():
    results, errors = {}, []

    def work(i):
        try:
            end = datetime(2100 + i, 1, 1, tzinfo=UTC)
            for _ in range(30):
                results[i] = until(lambda: datetime.now(UTC) < end).valid_until == end or errors.append(i)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=work, args=(i,)) for i in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(results) == 6


def test_freezegun_still_works_after_install():
    ephemerides.install()
    with freezegun.freeze_time("2020-02-29 13:00") as frozen:
        assert date.today() == date(2020, 2, 29) and datetime.now().hour == 13
        assert int(time.time()) == 1582981200
        frozen.tick(timedelta(days=1))
        assert date.today() == date(2020, 3, 1)
        f = until(lambda: date.today().year)
        assert f.value == 2020 and not f.exact
    assert date.today().year > 2020


def test_time_machine_still_works_after_install():
    ephemerides.install()
    with time_machine.travel(datetime(2020, 2, 29, tzinfo=UTC), tick=False):
        assert datetime.now(UTC) == datetime(2020, 2, 29, tzinfo=UTC)
        assert time.gmtime().tm_yday == 60
    assert date.today().year > 2020


def test_patched_types_behave_like_the_genuine_ones():
    ephemerides.install()
    now = datetime.now()
    assert isinstance(now, datetime) and isinstance(now, date) and not isinstance(date.today(), datetime)
    assert issubclass(datetime, date)

    class Mine(datetime):
        pass
    assert type(Mine(2020, 1, 1)) is Mine and isinstance(Mine.now(), Mine)
    assert pickle.loads(pickle.dumps(now)) == now
    assert datetime(2020, 1, 1) + timedelta(1) == datetime(2020, 1, 2)
    assert repr(datetime(2020, 1, 1)) == "datetime.datetime(2020, 1, 1, 0, 0)"
    assert {datetime(2020, 1, 1): 1}[datetime(2020, 1, 1)] == 1


def test_import_hook(tmp_path):
    (tmp_path / "shop.py").write_text(textwrap.dedent("""
        from datetime import datetime, timezone
        class Shop:
            closing = datetime(2101, 5, 1, tzinfo=timezone.utc)
            @property
            def is_open(self):
                return datetime.now(timezone.utc) < self.closing
    """))
    (tmp_path / "main.py").write_text(textwrap.dedent("""
        import ephemerides
        ephemerides.install_import_hook()
        import shop
        f = ephemerides.until(lambda: shop.Shop().is_open)
        print(f.valid_until.isoformat(), f.cause.line)
    """))
    p = subprocess.run([sys.executable, "main.py"], cwd=tmp_path, capture_output=True, text=True,
                       env={"PYTHONPATH": ephemerides.__path__[0] + "/..", "PATH": ""})
    assert p.stdout.split() == ["2101-05-01T00:00:00+00:00", "7"], p.stderr


def test_functions_that_change_the_local_zone():
    def new_year_in(zone, both=False):
        def f():
            old, here = os.environ.get("TZ"), datetime.now() if both else None
            os.environ["TZ"] = zone
            time.tzset()
            try:
                return (here or datetime.now()) < datetime(2100, 1, 1)
            finally:
                if old is None:
                    del os.environ["TZ"]
                else:
                    os.environ["TZ"] = old
                time.tzset()
        return until(f)
    name = time.tzname
    tokyo, lima = new_year_in("Asia/Tokyo"), new_year_in("America/Lima")
    assert abs(tokyo.valid_until - datetime(2099, 12, 31, 15, tzinfo=UTC)) < timedelta(seconds=1)
    assert abs(lima.valid_until - datetime(2100, 1, 1, 5, tzinfo=UTC)) < timedelta(seconds=1)
    assert not new_year_in("Asia/Tokyo", both=True).exact  # two zones in one value: no promise
    assert time.tzname == name
