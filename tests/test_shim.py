"""The shifted system clock, as untouched programs see it."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from ephemerides import shim

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs LD_PRELOAD")
YEAR = 365 * 86400


def under(shift_seconds: float, code: str, tmp_path) -> str:
    source = os.path.dirname(os.path.dirname(os.path.abspath(shim.__file__)))
    env = shim.environment({**os.environ, "PYTHONPATH": source}, int(shift_seconds * 1e6), time.time_ns(), shim.build())
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=tmp_path, timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.mark.parametrize("shift", [10 * YEAR, -3 * YEAR])
def test_every_way_to_read_the_clock(shift, tmp_path):
    out = under(shift, """if 1:
        import time, datetime, sqlite3, subprocess
        t = time.time()
        print(t, time.time_ns() / 1e9, datetime.datetime.now().timestamp(),
              time.clock_gettime(time.CLOCK_REALTIME),
              sqlite3.connect(":memory:").execute("select strftime('%s','now')").fetchone()[0],
              subprocess.check_output(["date", "+%s"]).decode().strip(),
              time.mktime(time.localtime()))
    """, tmp_path)
    for x in out.split():
        assert abs(float(x) - (time.time() + shift)) < 5, out


def test_new_files_look_new_and_waits_last_what_they_should(tmp_path):
    out = under(5 * YEAR, """if 1:
        import os, time, threading
        open("new", "w").close()
        age = time.time() - os.stat("new").st_mtime
        a = time.monotonic(); time.sleep(0.2); b = time.monotonic()
        c = threading.Condition()
        with c: c.wait(0.2)
        q = time.monotonic()
        print(age, b - a, q - b)
    """, tmp_path)
    age, slept, waited = map(float, out.split())
    assert -0.1 < age < 3 and 0.19 < slept < 1 and 0.19 < waited < 1


def test_monotonic_clock_is_left_alone(tmp_path):
    assert abs(float(under(YEAR, "import time; print(time.monotonic())", tmp_path)) - time.monotonic()) < 10


def test_only_readings_that_may_matter_are_counted(tmp_path):
    out = under(0, """if 1:
        import ssl, os, sqlite3, time
        from ephemerides.shim import native_counter
        count, seen = native_counter(), []
        def step(f):
            a = count(); f(); seen.append(count() - a)
        step(lambda: [ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT) for _ in range(30)])  # random numbers only
        step(lambda: sqlite3.connect(":memory:").execute("select date('now')").fetchone())
        step(time.monotonic)
        print(*seen)
    """, tmp_path)
    assert out == "0 1 0"


def test_an_instant_that_passes_at_a_chosen_reading(tmp_path):
    out = under(YEAR, """if 1:
        import time
        from ephemerides.shim import Turn
        before = time.time()
        at = 1_900_000_000
        t = Turn(at * 1_000_000, 4, 500)
        first = [time.time() for _ in range(2)]
        time.sleep(0.01)  # longer than expected: the clock waits
        first.append(time.time())
        then = [time.time() for _ in range(3)]
        read = t.over()
        print(all(at - 0.001 < x < at for x in first), all(at <= x < at + 1 for x in then), read,
              0 <= time.time() - before < 5)
    """, tmp_path)
    assert out == "True True 6 True"
