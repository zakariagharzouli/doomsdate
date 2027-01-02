"""``until``, ``cached``, ``changes``, and living next to other clock tools."""

from __future__ import annotations

import asyncio
import builtins
import copy
import ctypes
import functools
import io
import json
import linecache
import logging
import operator
import os
import pickle
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
import types
import uuid
import warnings
from datetime import date, datetime, timedelta, timezone
from datetime import time as dt_time
from zoneinfo import ZoneInfo

import freezegun
import pytest
import time_machine

import doomsdate
from doomsdate import cached, changes, rewrite, solver, timeline, until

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


def test_cached_is_right_within_the_last_microsecond():
    """``time.time()`` is finer than a microsecond: 2 % of these calls used to be wrong."""
    for _ in range(500):
        limit = time.time() + 0.0004

        @cached
        def before():
            return time.time() < limit
        while time.time() < limit - 2e-5:
            before()
        while True:
            late, answer = time.time() >= limit, before()
            if late:
                assert answer is False
                break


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
    doomsdate.install()
    with freezegun.freeze_time("2020-02-29 13:00") as frozen:
        assert date.today() == date(2020, 2, 29) and datetime.now().hour == 13
        assert int(time.time()) == 1582981200
        frozen.tick(timedelta(days=1))
        assert date.today() == date(2020, 3, 1)
        f = until(lambda: date.today().year)
        assert f.value == 2020 and not f.exact
    assert date.today().year > 2020


def test_time_machine_still_works_after_install():
    doomsdate.install()
    with time_machine.travel(datetime(2020, 2, 29, tzinfo=UTC), tick=False):
        assert datetime.now(UTC) == datetime(2020, 2, 29, tzinfo=UTC)
        assert time.gmtime().tm_yday == 60
    assert date.today().year > 2020


def test_patched_types_behave_like_the_genuine_ones():
    doomsdate.install()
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
        import doomsdate
        doomsdate.install_import_hook()
        import shop
        f = doomsdate.until(lambda: shop.Shop().is_open)
        print(f.valid_until.isoformat(), f.cause.line)
    """))
    p = subprocess.run([sys.executable, "main.py"], cwd=tmp_path, capture_output=True, text=True,
                       env={"PYTHONPATH": doomsdate.__path__[0] + "/..", "PATH": ""})
    assert p.stdout.split() == ["2101-05-01T00:00:00+00:00", "7"], p.stderr


def test_values_kept_after_the_call_are_ordinary_ones():
    kept = []

    def f():
        now = datetime.now()
        kept.extend([time.time(), int(time.time()), now, now.date(), now.time(), now - datetime(2020, 1, 1),
                     now.isoformat(), datetime.now(UTC), time.localtime()])

    until(f)
    for x in kept:
        base = time.struct_time if isinstance(x, tuple) else type(x).__mro__[1]
        y = pickle.loads(pickle.dumps(x))
        assert type(y) is base or type(y) is type(x), x
        for name in ("__repr__", "__str__", "__hash__"):
            assert getattr(x, name)() == getattr(y, name)(), (name, type(x))
        assert x == y and not x != y and f"{x}" == f"{y}" and [x] == [y] and copy.deepcopy(x) == x
        for name in dir(base):  # everything that takes no argument
            if name.startswith("_") and name not in ("__neg__", "__abs__", "__int__", "__float__", "__len__"):
                continue
            g = getattr(y, name, None)
            try:
                expected = g() if callable(g) else g
            except (TypeError, ValueError, OverflowError):
                continue
            got = getattr(x, name)
            got = got() if callable(got) else got
            if name not in ("now", "utcnow", "today"):
                assert got == expected and repr(got) == repr(expected), (name, type(x))


def test_numbers_stored_by_the_program_become_ordinary():
    class Limiter:
        __slots__ = ("since",)

    class Meter:
        pass

    slots, meter, table, line, many, pairs = Limiter(), Meter(), {}, [], set(), {}

    def f():
        year, now = date.today().year, time.time()
        slots.since = meter.at = now
        table[year] = {"y": year}
        line.extend([year, (year, [now]), ((year, 1), 2)])
        many.add(year)
        pairs[year, "a"] = 1
        return year

    year = until(f).value
    json.dumps([slots.since, meter.at, table, line, list(many), [*pairs]])  # native, and strict about types
    numbers = [slots.since, meter.at, *table, table[year]["y"], line[0], line[1][0], line[1][1][0], line[2][0][0],
               *many, next(iter(pairs))[0]]
    assert {type(x) for x in numbers} <= {int, float}
    assert many == {year} and pairs == {(year, "a"): 1} and table == {year: {"y": year}}


def test_changes_polls_what_it_cannot_follow():
    calls = []

    def f():
        calls.append(1)
        return time.time() > begin + 0.5, len(repr(time.time())) < 0  # looks at every digit

    begin = time.time()
    seen = []
    for r in changes(f, poll=0.05):
        seen.append(r.value)
        if len(seen) == 2:
            break
    assert seen == [(False, False), (True, False)] and len(calls) < 30


def test_native_code_may_ask_for_the_time_itself():
    """As extensions do: C code calls ``time.time_ns`` and reads the answer."""
    ask = ctypes.CFUNCTYPE(ctypes.c_longlong)(time.time_ns)

    def f():
        return ask() // (86_400 * 10 ** 9)

    r = until(f)
    assert r.exception is None and r.value == time.time_ns() // (86_400 * 10 ** 9)
    assert r.valid_until == r.computed_at, "read to the nanosecond by code that cannot be followed"

    whenever = pytest.importorskip("whenever")  # in Rust

    def g():
        return str(whenever.Instant.now().to_tz("Europe/Paris").date())

    r = until(g)
    assert r.exception is None and r.value == str(whenever.Instant.now().to_tz("Europe/Paris").date())
    assert r.valid_until == r.computed_at


def test_an_exception_provoked_by_us_is_never_a_result():
    def f():
        try:
            return ctypes.c_int(date.today().year).value + len("abc"[operator.index(date.today().month):])
        except TypeError as e:
            raise ValueError("wrapped") from e

    r = until(f)
    assert r.exception is None and r.value >= date.today().year


def test_asynchronous_functions_are_refused():
    async def f():
        return date.today().day

    for use in (until, cached):
        with pytest.raises(TypeError, match="asynchronous"):
            use(f)
    r = until(lambda: asyncio.run(f()))
    assert r.value == date.today().day and r.valid_until is not None

    def g():
        return f()

    r = until(g)
    r.value.close()
    assert r.valid_until == r.computed_at


def test_our_own_functions_are_left_alone():
    """``until(date.today)`` used to instrument this very package."""
    for f, args in ((date.today, ()), (time.time, ()), (time.strftime, ("%Y",)), (datetime.now, ())):
        assert until(f, *args).exception is None
    assert until(date.today).valid_until - until(date.today).computed_at < timedelta(days=1.01)

    class Call:
        def __call__(self):
            return f"{date.today().year}" + "x" * date.today().year

    new_year = datetime(date.today().year + 1, 1, 1).astimezone()
    for f in (Call(), functools.partial(lambda k: date.today().year + k, 3)):
        assert abs(until(f).valid_until - new_year) < timedelta(seconds=1)


def test_followed_functions_may_use_this_package_themselves():
    @cached
    def inner(k):
        return date.today().day + k

    @cached
    def outer():
        return inner(1) * 10

    midnight = datetime.combine(date.today() + timedelta(days=1), datetime.min.time()).astimezone()
    inner(1)  # already in the cache: the outer call must notice the date all the same
    r = until(outer.__wrapped__)
    assert r.value == (date.today().day + 1) * 10 and abs(r.valid_until - midnight) < timedelta(seconds=1)
    assert outer() == r.value and inner.cache_info()["misses"] == 1

    def ask():
        return until(inner.__wrapped__, 1).valid_until

    r = until(ask)
    assert r.valid_until == r.computed_at
    start = datetime(2027, 3, 1, 12, tzinfo=timezone.utc)
    t = timeline(outer.__wrapped__, start, start + timedelta(days=2))
    assert [p.value for p in t] == [20, 30, 40]


def test_a_function_without_source_promises_nothing():
    text = "import datetime, re\ndef f():\n    return re.sub('x', lambda m: str(datetime.date.today()), 'x')\n"
    known, unknown = {}, {}
    exec(compile(text, "<doomsdate test 1>", "exec"), unknown)
    r = until(unknown["f"])
    assert r.value == str(date.today()) and r.valid_until == r.computed_at

    linecache.cache["<cell 2>"] = (len(text), None, text.splitlines(True), "<cell 2>")  # as notebooks do
    exec(compile(text, "<cell 2>", "exec"), known)
    r = until(known["f"])
    assert r.value == str(date.today()) and timedelta(0) < r.valid_until - r.computed_at < timedelta(days=1.01)


def test_a_doubtful_failure_is_checked_without_us():
    """Native code that insists on a genuine ``int``, deep inside an object."""
    import marshal

    class Box:
        def __iter__(self):
            return iter([date.today().year])

    def f():
        return marshal.dumps(functools.reduce(lambda a, b: [b], Box(), 0))

    r = until(f)
    assert r.exception is None and marshal.loads(r.value) == [date.today().year]

    def g():
        return date.today().year + "a"

    r = until(g)
    assert "unsupported operand type(s) for +: 'int' and 'str'" in str(r.exception)


def test_genuine_dates_can_still_be_pickled(tmp_path):
    code = textwrap.dedent("""
        import pickle, copy, datetime as dt
        d = dt.datetime(2030, 1, 2, 3, 4, tzinfo=dt.timezone.utc)
        kept = [d, d.date(), d.timetz(), dt.timedelta(1, 2, 3), dt.timezone.utc, {d: [d]}]
        import doomsdate
        doomsdate.until(lambda: dt.datetime.now().year)
        for protocol in range(pickle.HIGHEST_PROTOCOL + 1):
            assert pickle.loads(pickle.dumps(kept, protocol)) == kept
        assert copy.deepcopy(kept) == kept
        print(pickle.dumps(kept, 2).hex())
    """)
    file = tmp_path / "dates.py"
    file.write_text(code)
    p = subprocess.run([sys.executable, str(file)], capture_output=True, text=True,
                       env={"PYTHONPATH": doomsdate.__path__[0] + "/..", "PATH": ""})
    assert p.returncode == 0, p.stderr
    read = "import pickle; print(pickle.loads(bytes.fromhex(input()))[0])"  # where nothing is patched
    q = subprocess.run([sys.executable, "-I", "-c", read], input=p.stdout, capture_output=True, text=True)
    assert q.stdout.strip() == "2030-01-02 03:04:00+00:00", q.stderr


def test_a_bug_of_this_package_never_breaks_the_program(monkeypatch):
    from doomsdate import values

    def f():
        return datetime.now().strftime("%Y-%m-%d").split("-")[0] >= "2020"

    monkeypatch.setattr(values, "_whole", None)
    with pytest.warns(RuntimeWarning, match="TypeError"):
        r = until(f)
    assert r.value is True and r.exception is None and not r.exact and r.valid_until == r.computed_at
    with pytest.raises(RuntimeError, match="failed to follow"):
        timeline(f, datetime(2030, 1, 1, tzinfo=UTC), datetime(2030, 2, 1, tzinfo=UTC))


def test_a_timeline_can_be_given_limited_time():
    def seconds_left():
        return int((datetime(2028, 1, 1) - datetime.now()).total_seconds()) // 7 % 3

    a = datetime(2026, 1, 1, tzinfo=UTC)
    begin = time.monotonic()
    t = timeline(seconds_left, a, a + timedelta(days=700), max_seconds=0.5)
    assert time.monotonic() - begin < 20 and not t.complete
    assert timeline(lambda: date.today().year, a, a + timedelta(days=700), max_seconds=60).complete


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


def test_several_threads_at_once(tmp_path):
    """The very first calls, which install everything, may come together."""
    code = """if True:
        import sys, time
        from concurrent.futures import ThreadPoolExecutor
        from datetime import datetime, timedelta, timezone
        from zoneinfo import ZoneInfo
        from doomsdate import until
        zones = [ZoneInfo(z) for z in ("Europe/Paris", "Asia/Kolkata", "UTC", "America/New_York")]
        def one(i):
            z, at = zones[i % 4], datetime(2027, 1, 4, tzinfo=timezone.utc) + timedelta(hours=i * 7)
            r = until(lambda: f"{datetime.now(z):%A}", _at=at)
            midnight = datetime.combine(at.astimezone(z).date() + timedelta(days=1), datetime.min.time(), z)
            return r.value == at.astimezone(z).strftime("%A") and r.valid_until == midnight
        sys.setswitchinterval(1e-6)  # as on a loaded machine
        with ThreadPoolExecutor(8) as ex:
            print(all(ex.map(one, range(400))))
    """
    file = tmp_path / "threads.py"  # given with -c, the program would have no source
    file.write_text(code)
    p = subprocess.run([sys.executable, str(file)], capture_output=True, text=True, env={
        **os.environ, "PYTHONPATH": os.path.join(os.path.dirname(__file__), "..", "src")})
    assert p.stdout == "True\n", p.stderr


def test_clocks_kept_from_before_or_asked_by_native_code():
    here = os.path.dirname(__file__)
    p = subprocess.run([sys.executable, os.path.join(here, "kept_clocks.py")], capture_output=True, text=True, env={
        **os.environ, "PYTHONPATH": os.path.join(here, "..", "src"), "TZ": "UTC"})
    assert p.stdout == "done\n", p.stdout + p.stderr


def test_functions_are_told_apart_and_none_runs_unnoticed(tmp_path, monkeypatch):
    (tmp_path / "eph_defs.py").write_text(textwrap.dedent("""
        import json
        from datetime import date

        def make(k):
            return lambda: json.loads(json.dumps([date.today().month * k]))[0]

        class Base:
            def __init__(self):
                self.month = json.dumps({"m": date.today().month})

            @property
            def year(self):
                return json.dumps(date.today().year)

            def __add__(self, other):
                return json.dumps(other)
    """))
    (tmp_path / "eph_uses.py").write_text(textwrap.dedent("""
        import json
        from datetime import date
        import eph_defs

        class Derived(eph_defs.Base):
            pass

        same, line = lambda: date.today().year, lambda: date.today().month
        table = {"a": eph_defs.make(1), "b": eph_defs.make(2)}
        kept = [Derived()]

        def inherited(): return Derived().month
        def by_property(): return kept[0].year
        def by_operator(): return kept[0] + date.today().year
        def by_table(k): return table[k]()
    """))
    monkeypatch.syspath_prepend(str(tmp_path))
    import eph_uses as m
    year = datetime(date.today().year + 1, 1, 1).astimezone()
    month = datetime(date.today().year + date.today().month // 12, date.today().month % 12 + 1, 1).astimezone()
    for f, args, value, end in (
            (m.same, (), date.today().year, year), (m.line, (), date.today().month, month),
            (m.inherited, (), json.dumps({"m": date.today().month}), month),
            (m.by_table, ("a",), date.today().month, month), (m.by_table, ("b",), 2 * date.today().month, month),
            (m.by_property, (), json.dumps(date.today().year), year),
            (m.by_operator, (), json.dumps(date.today().year), year)):
        first, second = until(f, *args), until(f, *args)
        assert first.value == second.value == value
        assert abs(second.valid_until - end) < timedelta(seconds=1), second.cause
        assert first.valid_until == first.computed_at or abs(first.valid_until - end) < timedelta(seconds=1)


def test_a_source_edited_since_it_was_loaded_is_not_trusted(tmp_path, monkeypatch):
    file = tmp_path / "eph_edited.py"
    file.write_text("from datetime import date\ndef f(): return date.today().day + 1\ndef g(): return date.today().day\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    import eph_edited
    file.write_text("from datetime import date\ndef f(): return date.today().day + 2\ndef g(): return date.today().day\n")
    r = until(eph_edited.f)
    assert r.value == date.today().day + 1 and r.valid_until == r.computed_at and "changed" in r.cause.expression
    assert until(eph_edited.g).valid_until > r.valid_until


def _reads_its_log():
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d"))
    log = logging.Logger("mine")
    log.addHandler(handler)
    log.warning("hello")
    return out.getvalue()


def _only_logs():
    log = logging.Logger("theirs")
    log.addHandler(logging.StreamHandler(open(os.devnull, "w")))
    log.warning("the time of this record is nobody's business")
    return date.today().year


def test_a_log_that_the_program_reads_again_is_part_of_the_result():
    r = until(_reads_its_log)
    midnight = datetime.combine(date.today() + timedelta(1), dt_time(0)).astimezone(timezone.utc)
    assert r.valid_until <= midnight  # long before, in the versions where ``logging`` rounds milliseconds
    r = until(_only_logs)
    assert (r.valid_until.astimezone().month, r.valid_until.astimezone().day) == (1, 1)


def test_identifiers_made_of_the_time_last_no_time():
    r = until(lambda: str(uuid.uuid1()))
    assert r.valid_until - r.computed_at < timedelta(milliseconds=1)


def test_the_rest_of_the_program_keeps_genuine_dates():
    """Once installed, the package must change nothing for code that looks at types, native code first."""
    until(lambda: 1)
    for x in (datetime.now(), datetime(2020, 1, 1), date.today(), timedelta(1),
              datetime.fromtimestamp(0), datetime.combine(date.today(), dt_time(8)),
              until(date.today).value, until(lambda: date.today() - date(2020, 1, 1)).value):
        assert type(x) in (datetime, date, timedelta)
    db = sqlite3.connect(":memory:")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert db.execute("select ?", (date(2020, 1, 1),)).fetchone() == ("2020-01-01",)

    class Mine(datetime):
        pass
    assert type(Mine.now()) is type(Mine.today()) is type(Mine.fromtimestamp(0)) is type(Mine.utcnow()) is Mine
    assert pickle.loads(pickle.dumps(datetime.max)) == datetime.max


def test_what_the_program_keeps_from_a_followed_call_is_genuine():
    kept = {}

    def f():
        now = datetime.now()
        kept.update(now=now, day=now.date(), age=now - datetime(2020, 1, 1), year=now.year)
        kept["me"] = kept  # a cycle
        return now.year
    until(f)
    assert [type(kept[k]) for k in ("now", "day", "age", "year")] == [
        datetime, date, timedelta, int]


def test_objects_destroyed_with_the_interpreter_and_loops_that_must_not_block(tmp_path):
    (tmp_path / "eph_end.py").write_text(textwrap.dedent("""
        import asyncio, builtins, datetime, os, sys
        from doomsdate import until

        class Last:
            def __del__(self, write=os.write):
                self.n = 5
                self.n += 1
                text = f"{self.n!r:>3}|{'x' in 'xyz'}|{'%d' % self.n}|{[c for c in 'ab'][-1]}|{len('abc')}"
                write(1, text.encode())

        class Helper:
            @property
            def year(self):
                return datetime.date.today().year

        def f():
            return LAST is not None and datetime.date.today().year

        async def main():
            genuine, stat = asyncio.get_running_loop, os.stat
            def forbidden(*a, **k):
                try:
                    genuine()
                except RuntimeError:
                    return stat(*a, **k)
                raise SystemExit("blocking call in the loop")
            os.stat = forbidden
            try:
                return until(f), until(lambda: Helper().year)
            finally:
                os.stat = stat

        LAST = Last()
        assert all(r.result() >= 2026 for r in asyncio.run(main()))
        """))
    p = subprocess.run([sys.executable, str(tmp_path / "eph_end.py")], capture_output=True, text=True, env={
        **os.environ, "PYTHONPATH": os.path.join(os.path.dirname(__file__), "..", "src")})
    assert (p.stdout, p.stderr) == ("  6|True|6|b|3", "")


def test_extensions_are_called_from_the_module_of_the_program():
    assert rewrite._foreign(globals)() is globals()  # what SWIG looks at to import relatively
    assert rewrite._foreign(dict)(a=1) == {"a": 1}


def test_a_wall_time_that_does_not_exist_every_month():
    paris = ZoneInfo("Europe/Paris")

    def f():
        return datetime.now().replace(day=30, hour=2, minute=30).replace(tzinfo=paris).astimezone(timezone.utc).hour

    t = timeline(f, datetime(2027, 1, 1, tzinfo=timezone.utc), datetime(2027, 5, 1, tzinfo=timezone.utc))
    assert t.complete
    assert [(p.start.month, p.start.day, p.value if p.exception is None else type(p.exception)) for p in t] == [
        (1, 1, 1), (2, 1, ValueError), (3, 1, 0)]


def test_an_error_of_ours_does_not_reach_the_program(monkeypatch):
    def broken(*_):
        raise RuntimeError("bug")

    monkeypatch.setattr(solver, "STRICT", False)
    monkeypatch.setattr(solver.Guard, "_plan", broken)
    with pytest.warns(RuntimeWarning, match="promises nothing"):
        r = until(lambda: "new year" if date.today().month == datetime.now().year - 2000 else "no")
    assert r.value == "no" and r.valid_until <= r.computed_at + timedelta(milliseconds=50)


run, value_of = [builtins.exec, builtins.eval]  # under another name, as in ``six``


def test_exec_and_eval_under_another_name():
    def f():
        x = date.today().year
        run("MADE_BY_EXEC = 5\ndef made_by_exec(): return MADE_BY_EXEC")
        run("global MADE_GLOBAL\nMADE_GLOBAL = 6")
        box = {}
        run("y = 7", None, box)
        run("z = 8", box)
        return (value_of("x + 1"), "MADE_BY_EXEC" in globals(), MADE_GLOBAL, box["y"], box["z"],  # noqa: F821
                value_of("y", {"y": x}) == x)

    r = until(f)
    assert r.value == f() == (date.today().year + 1, False, 6, 7, 8, True) and r.valid_until.month == r.valid_until.day == 1
    module = types.ModuleType("made")
    code = rewrite.compile_rewritten(
        "import builtins\nrun = getattr(builtins, 'exec')\nrun('def g(x): return x + 1')\nh = g(1)\n", "made.py")
    rewrite.rt.live += 1
    try:
        exec(code, vars(module))  # the text of a module defines its names there
    finally:
        rewrite.rt.live -= 1
    assert module.h == 2


def test_lazy_objects_of_a_module_are_left_asleep(tmp_path):
    """``isinstance`` alone wakes up the proxies of Celery, Werkzeug or Django."""
    (tmp_path / "lazy_shop.py").write_text(textwrap.dedent("""
        import datetime, zlib, types
        zlib.crc32.__module__ = types.ModuleType("zlib")  # as psutil does with its own functions
        class Proxy:
            __slots__ = ("name",)
            def _wake(self, *a): raise RuntimeError("woken up too early")
            __class__ = property(_wake)
            __getattr__ = _wake
        later = Proxy()
        def price():
            return 9 if datetime.date.today() < datetime.date(2101, 3, 1) else 12, zlib.crc32(b"now")
    """))
    (tmp_path / "main.py").write_text(textwrap.dedent("""
        import lazy_shop
        from doomsdate import until
        print(until(lazy_shop.price).valid_until)
    """))
    p = subprocess.run([sys.executable, "main.py"], cwd=tmp_path, capture_output=True, text=True,
                       env={"PYTHONPATH": doomsdate.__path__[0] + "/..", "PATH": "", "TZ": "UTC"})
    assert p.stdout.startswith("2101-03-01 00:00:00"), p.stderr


def test_the_condition_named_is_the_one_that_turns():
    """Many conditions at the same place are summed up: which one sets the end?"""
    limits = [datetime(y, 1, 1, tzinfo=UTC) for y in range(1970, 2100)]

    def era():
        now = datetime.now(UTC)
        return sum(now >= x for x in limits)
    r = until(era)
    assert r.valid_until == datetime(datetime.now(UTC).year + 1, 1, 1, tzinfo=UTC)
    assert str(r.valid_until.year) in r.cause.expression


def test_a_zone_that_no_longer_changes_did_change(monkeypatch):
    """Iran gave up daylight saving time in 2022: a run made later must not speak for the summers before."""
    from doomsdate.api import execute
    from doomsdate.record import Recorder

    def ahead():
        return (datetime.now() - datetime.utcnow()).seconds // 60

    at, lo, hi = (int(datetime(y, 1, 1, tzinfo=timezone.utc).timestamp()) * 10**6 for y in (2025, 2021, 2030))
    monkeypatch.setenv("TZ", "Asia/Tehran")
    time.tzset()
    try:
        ex = execute(ahead, at=at, frozen=True, lo=lo - at, hi=hi - at)
        region = Recorder(lo, hi, at).solve(ex.trace.bucket)[0].shift(at)
    finally:
        monkeypatch.undo()
        time.tzset()
    day = 86_400 * 10**6
    assert ex.value == 210
    assert region.at(lo) and region.at(at) and region.at(hi - day)
    assert region.at(lo + 200 * day) is None  # July 2021


def test_a_module_imported_in_an_event_loop_where_files_may_not_be_read(tmp_path, monkeypatch):
    """Guards such as blockbuster let imports read files, and nothing else."""
    (tmp_path / "late_module.py").write_text("import datetime\ndef year(): return datetime.date.today().year\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    async def f():
        import late_module
        return late_module.year()

    def forbidden(*a, **k):
        raise RuntimeError("blocking call")
    monkeypatch.setattr(builtins, "open", forbidden)
    monkeypatch.setattr(io, "open", forbidden)
    for _ in range(2):  # written to the cache, then read from there
        r = doomsdate.until(lambda: asyncio.run(f()))
        assert r.value == date.today().year and r.valid_until.astimezone().month == 1
        sys.modules.pop("late_module")
    assert list((tmp_path / "cache").rglob("*")), "nothing was cached"


@pytest.mark.parametrize("fmt, unit", [("%-d", "day"), ("%_d/%-m", "day"), ("%e %^b", "day"), ("%-j", "day"), ("%k", "hour"),
                                       ("%-I h", "hour"), ("%-Y", "year"), ("%C%-y", "year"), ("%-d %H", "hour")])
def test_formats_of_the_c_library(fmt, unit):
    """``%-d``, ``%e``… say no more than ``%d``."""
    def f():
        return datetime.now(timezone.utc).strftime(fmt)

    def said():
        return bool(datetime.now(timezone.utc).strftime(fmt))
    at = datetime(2027, 3, 4, 5, 6, 7, tzinfo=timezone.utc)
    r = doomsdate.until(f, _at=at)
    assert r.value == at.strftime(fmt)
    assert r.valid_until == {"day": datetime(2027, 3, 5, tzinfo=timezone.utc), "year": datetime(2028, 1, 1, tzinfo=timezone.utc),
                             "hour": datetime(2027, 3, 4, 6, tzinfo=timezone.utc)}[unit]
    q = doomsdate.until(said, _at=at)
    assert q.value is True and (q.valid_until is None or q.valid_until.year > 2030)


def test_native_callback_captured_before_clock_installation():
    from doomsdate.clock import real

    # ctypes keeps the original function even after the time module is patched.
    ask = ctypes.CFUNCTYPE(ctypes.c_longlong)(real["time_ns"])

    def day():
        return ask() // (86_400 * 10 ** 9)

    forecast = until(day)
    assert forecast.exception is None
    assert forecast.valid_until == forecast.computed_at
