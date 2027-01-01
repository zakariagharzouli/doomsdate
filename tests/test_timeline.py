"""The computed future of ordinary functions, against real executions."""

from __future__ import annotations

import calendar
import importlib
import inspect
import linecache
import os
import random
import time
import warnings
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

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


def _recent(r: random.Random) -> str:
    """A condition such as programs write to know whether something is recent: two readings, often rounded."""
    sec = lambda: r.choice([  # noqa: E731
        "int(time.time())", "time.time()", "time.time_ns() // 10**9", "calendar.timegm(time.gmtime())", "round(time.time())",
        "calendar.timegm(time.localtime())", "calendar.timegm(datetime.now(UTC).utctimetuple())", "math.ceil(time.time())",
        "int(datetime.now().timestamp())", "(datetime.now(UTC) - BORN_UTC) // timedelta(seconds=1)",
        "int(time.time() * 1000) // 1000", "-int(-time.time())", "int(time.time() - LATER)", "-math.floor(-time.time())",
        "(datetime.now() - BORN).days * 86400 + (datetime.now() - BORN).seconds", "int((datetime.now() - BORN).total_seconds())"])
    day = lambda: r.choice([  # noqa: E731
        "datetime.now()", "datetime.now().replace(microsecond=0)", "datetime.now().replace(second=0, microsecond=0)",
        "datetime.now().replace(minute=0, second=0, microsecond=0)", "datetime.utcnow().replace(microsecond=0)",
        "datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)", "datetime.fromtimestamp(int(time.time()))",
        "datetime.now().replace(second=30, microsecond=0)", "datetime.now(PARIS).replace(tzinfo=None, microsecond=0)"])
    aware = lambda: r.choice([  # noqa: E731
        "datetime.now(UTC)", "datetime.now(UTC).replace(microsecond=0)", "datetime.now(PARIS).replace(microsecond=0)",
        "datetime.now(PARIS).replace(hour=0, minute=0, second=0, microsecond=0)", "datetime.now(INDIA).replace(minute=0, second=0, microsecond=0)",
        "datetime.now(INDIA).replace(hour=0, minute=0, second=0, microsecond=0)", "datetime.fromtimestamp(int(time.time()), UTC)"])
    op = r.choice(["<", "<=", ">", ">=", "==", "!="])
    c = r.choice([0, 0.5, 0.7, 1, 1, 1.3, 1.5, 2, 2.5, 5, 60, 1800, 3599, 3600, 3601, 5400, 7200, 86399, 86400, 86401, 90000])
    c, two = r.choice([c, -c]), r.choice([day, aware])
    return r.choice([
        lambda: f"abs({sec()} - {sec()}) {op} {abs(c)}", lambda: f"{sec()} - {sec()} {op} {c}", lambda: f"{sec()} + {c} {op} {sec()}",
        lambda: f"{two()} - {two()} {op} timedelta(seconds={c})", lambda: f"abs({two()} - {two()}) {op} timedelta(seconds={abs(c)})",
        lambda: f"abs(({two()} - {two()}).total_seconds()) {op} {abs(c)}", lambda: f"({two()} - {two()}).days {op} {c // 40000}",
        lambda: f"{two()} + timedelta(seconds={c}) {op} {two()}", lambda: f"int(({two()} - {two()}).total_seconds()) {op} {c}",
        lambda: f"({two()}.date() - {two()}.date()).days {op} {c // 40000}", lambda: f"abs({sec()} - {sec()}) * 3 {op} {abs(c)}",
        lambda: f"({two()} - {two()}) / timedelta(hours=1) {op} {c / 3600}", lambda: f"{sec()} % 60 - {sec()} % 60 {op} {c}"])()


def _module(folder, monkeypatch, name: str, texts: list[str]):
    """Each text becomes the body of a function, in a file: what is typed on the fly is not followed."""
    (folder / f"{name}.py").write_text(
        "import calendar, math, time\nfrom datetime import datetime, timedelta, timezone\nfrom zoneinfo import ZoneInfo\n"
        "UTC, PARIS, INDIA = timezone.utc, ZoneInfo('Europe/Paris'), ZoneInfo('Asia/Kolkata')\n"
        f"BORN, BORN_UTC, LATER = datetime(1970, 1, 1), datetime(1970, 1, 1, tzinfo=UTC), {time.time() + 4e6}\n"
        + "".join(f"def f{i}():\n    return {t}\n" for i, t in enumerate(texts)))
    monkeypatch.syspath_prepend(str(folder))
    sys.modules.pop(name, None)
    return importlib.import_module(name)


@pytest.mark.parametrize("zone", ["UTC", "Europe/Paris", "Asia/Kolkata", "Australia/Lord_Howe"])
def test_conditions_on_two_readings(tmp_path, monkeypatch, local_zone, zone):
    """``int(time()) - int(time()) < 5``: whatever is promised was checked nowhere else, and must hold."""
    local_zone(zone)
    r = random.Random(f"{zone} {os.environ.get('SEED', 1)}")
    texts = [_recent(r) for _ in range(int(os.environ.get("CONDITIONS", 120)))]
    recent = _module(tmp_path, monkeypatch, "recent", texts)
    from ephemerides.api import execute
    from ephemerides.nodes import TzTransitions
    day = 86_400_000_000
    solved = 0
    turns = [TzTransitions.of(z).after(now) for z in (None, ZoneInfo("Europe/Paris"))
             for now in (int((time.time() + d * 86400) * 1e6) for d in (-290, -150, 0, 150, 300))]
    turns = [t for t in turns if t < (time.time() + 499 * 86400) * 1e6] * 6
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for i, text in enumerate(texts):
            ex = execute(getattr(recent, f"f{i}"), lo=-300 * day, hi=500 * day)
            for g in ex.trace.bucket.guards:
                spans, exact = g.truth(-300 * day, 500 * day)
                solved += exact
                if os.environ.get("SHOW") and not exact:
                    print("UNSOLVED", text, "|", ex.value, spans.measure() / 3.6e9)
                now = ex.launch
                near = [(now + r.randrange(-300 * day, 500 * day)) // u * u - now + half + r.randrange(-3, 60)
                        for u in (1, 1_000_000, 60_000_000, 3_600_000_000, day) for half in (0, 500_000) for _ in range(9)]
                near += [t - now + r.randrange(-2, 30) * 3_600_000_000 * r.choice([0, 1]) + r.randrange(-60, 60) for t in turns]
                edges = [x + d for a, b in r.sample(spans.pairs, min(20, len(spans.pairs))) for x in (a, b) for d in (-1, 0, 1)]
                for s in [0, *near, *edges]:
                    if -300 * day <= s < 500 * day and (spans.at(s) is not None) != g.holds(s):
                        assert not exact and spans.at(s) is None, (text, repr(g), s)
    assert solved > len(texts) * 0.5


@pytest.mark.parametrize("text", [
    "abs(int(time.time()) - int(time.time())) < 5", "abs(int(time.time()) - int(time.time())) <= 1",
    "int(time.time()) + 3600 > int(time.time())", "calendar.timegm(time.gmtime()) + 300 > time.time()",
    "datetime.now() - datetime.now().replace(microsecond=0) < timedelta(seconds=1)",
    "abs(datetime.now(UTC).replace(microsecond=0) - datetime.now(UTC).replace(microsecond=0)) < timedelta(seconds=2)",
    "datetime.now().replace(microsecond=0) + timedelta(hours=1) > datetime.now()",
    "datetime.fromtimestamp(int(time.time()) + 60, UTC) > datetime.now(UTC)",
    "datetime.fromtimestamp(int(time.time())) - datetime.now() < timedelta(seconds=2)",
    "abs((datetime.now(PARIS).replace(microsecond=0) - datetime.now(UTC)).total_seconds()) < 2",
    "calendar.timegm(time.localtime()) - calendar.timegm(time.gmtime()) < 60",  # tzlocal
    "int(datetime.now().timestamp()) == calendar.timegm(datetime.now(UTC).utctimetuple()) + 3600"])
def test_recent_things_stay_recent(text, tmp_path, monkeypatch, local_zone):
    local_zone("Africa/Algiers" if "3600" in text and "timestamp" in text else "UTC")
    f = _module(tmp_path, monkeypatch, "recent_one", [text]).f0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        r = until(f)
    assert r.value is f() and r.valid_until is None, (r.valid_until, r.cause)


def test_timegm_as_a_whole(local_zone):
    local_zone("Africa/Algiers")
    rng = random.Random(5)
    for i in range(300):
        at = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=rng.randrange(-10**16, 10**16))
        f, t = [(lambda: calendar.timegm(time.gmtime()), at), (lambda: calendar.timegm(datetime.now(UTC).utctimetuple()), at),
                (lambda: calendar.timegm(datetime.now().timetuple()), at.astimezone())][i % 3]
        r = until(f, _at=at)
        assert r.value == calendar.timegm(t.timetuple()) and type(r.value) is int
        assert r.valid_until == at.replace(microsecond=0) + timedelta(seconds=1)
