"""The scanner, end to end, on a suite whose bombs are known."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs LD_PRELOAD")


def doomsdate(*args: str, cwd: str, **env: str) -> subprocess.CompletedProcess:
    path = os.pathsep.join([os.path.join(HERE, "..", "src"), os.environ.get("PYTHONPATH", "")])
    return subprocess.run([sys.executable, "-m", "doomsdate", *args], cwd=cwd, capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": path, "TZ": "UTC", **env}, timeout=300)


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    folder = tmp_path_factory.mktemp("demo")
    shutil.copy(os.path.join(HERE, "suite_demo.py"), folder / "test_demo.py")
    before = sorted(os.listdir(folder))
    p = doomsdate("scan", "--from", "2026-07-01T10:00", "--years", "10", "--json", "out.json", "-q", "--",
                    sys.executable, "-B", "-m", "pytest", "-q", cwd=str(folder))
    assert p.returncode == 1, p.stderr
    assert sorted(set(os.listdir(folder)) - {"out.json", "__pycache__"}) == before, "left something behind"
    return json.loads((folder / "out.json").read_text()), p.stdout


EXPECTED = {
    "test_coupon": "2031-06-01T12:00:00+00:00",
    "test_leap_day": "2028-02-29T00:00:00+00:00",
    "test_sunday": "2026-07-05T00:00:00+00:00",
    "test_token": "2030-01-01T00:00:00+00:00",
    "test_age": "2030-05-17T00:00:00+00:00",
    "test_tomorrow": "2026-07-31T00:00:00+00:00",
    "test_licence": "2030-01-01T00:00:00+00:00",
    "test_import_time": "2032-01-01T00:00:00+00:00",
    "test_abroad": "2028-12-31T15:00:00+00:00",
}


def test_exact_instants(report):
    changes = {c["test"].split("::")[1]: c for c in report[0]["changes"]}
    for name, instant in EXPECTED.items():
        c = changes[name]
        assert c["from"][:19] == instant[:19], (name, c)
        assert c["exact"] and c["confirmed"] and c["after"] == "failed"


def test_condition_and_line(report):
    lines = open(os.path.join(HERE, "suite_demo.py"), encoding="utf-8").read().splitlines()
    for c in report[0]["changes"]:
        name = c["test"].split("::")[1]
        if name in EXPECTED:
            assert c["file"].endswith("test_demo.py") and c["line"], c
            assert "assert" in lines[c["line"] - 1] or "return" in lines[c["line"] - 1], (name, c)


def test_native_code_is_found_by_sampling_and_said_so(report):
    data = report[0]
    changes = {c["test"].split("::")[1]: c for c in data["changes"]}
    sampled = {k.split("::")[1] for k in data["sampled_only"]}
    assert {"test_sqlite", "test_subprocess"} <= sampled
    assert not sampled & set(EXPECTED)
    assert changes["test_sqlite"]["from"].startswith("2033-01-01")
    assert changes["test_subprocess"]["from"].startswith("2034-01-01")


def test_disturbed_tests_are_bisected_untouched(report):
    c = next(c for c in report[0]["changes"] if c["test"].endswith("test_disturbed"))
    last, first = map(datetime.fromisoformat, c["between"])
    assert last < datetime(2029, 1, 1, tzinfo=timezone.utc) <= first
    assert first - last < timedelta(minutes=5) and not c["exact"]


def test_no_false_alarm(report):
    data = report[0]
    names = {c["test"].split("::")[1] for c in data["changes"]}
    assert not names & {"test_no_clock", "test_always_right", "test_relative_deadline", "test_already_broken"}
    assert data["failing_today"] == 1
    assert data["never_look_at_the_clock"] >= 1


def test_text_report(report):
    text = report[1]
    assert "test_coupon" in text and "2031-06-01 12:00:00" in text and "confirmed" in text


def test_exit_status_when_nothing_changes(tmp_path):
    (tmp_path / "test_ok.py").write_text("import time\ndef test_a(): assert time.time() > 0\n")
    p = doomsdate("scan", "-q", "--years", "2", "--", sys.executable, "-m", "pytest", cwd=str(tmp_path))
    assert p.returncode == 0, p.stdout + p.stderr
    assert "No test was found" in p.stdout


def test_exit_status_when_it_cannot_run(tmp_path):
    p = doomsdate("scan", "-q", "--", sys.executable, "-c", "print('not pytest')", cwd=str(tmp_path))
    assert p.returncode == 2 and "not pytest" in p.stderr
    p = doomsdate("scan", "-q", "--", "/does/not/exist", cwd=str(tmp_path))
    assert p.returncode == 2


def test_projects_own_options_are_kept(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = -k chosen --maxfail=1\n")
    (tmp_path / "test_a.py").write_text(
        "from datetime import date\n"
        "def test_chosen(): assert date.today().year < 2029\n"
        "def test_other(): assert False\n")
    p = doomsdate("scan", "-q", "--from", "2026-07-01", "--json", "-", "--", sys.executable, "-m", "pytest",
                    cwd=str(tmp_path), PYTEST_ADDOPTS="-x")
    data = json.loads(p.stdout)
    assert data["tests"] == 1
    assert [c["from"][:10] for c in data["changes"]] == ["2029-01-01"]


HEAD = "import datetime\nlate = datetime.date.today() >= datetime.date(2028, 3, 1)\n"
STOPS = {  # files, tests that fail, what is said about it
    "file": ({"test_a.py": HEAD + "assert not late, 'old'\ndef test_a(): pass\n", "test_z.py": "def test_z(): pass\n"},
             ["test_a.py::test_a"], "cannot be loaded: test_a.py:3: AssertionError: old"),
    "package": ({"pk/__init__.py": HEAD + "assert not late, 'old'\n", "pk/test_a.py": "def test_a(): pass\n",
                 "test_z.py": "def test_z(): pass\n"},
                ["pk/test_a.py::test_a"], "cannot be loaded: pk/__init__.py:3: AssertionError: old"),
    "conftest": ({"conftest.py": HEAD + "assert not late, 'old'\n", "test_a.py": "def test_a(): pass\n"},
                 ["test_a.py::test_a"], "cannot be loaded: conftest.py:3: AssertionError: old"),
    "exit": ({"test_a.py": HEAD + "import pytest\ndef test_a():\n    if late: pytest.exit('stop')\ndef test_z(): pass\n"},
             ["test_a.py::test_a"], "stopped the run: Exit('stop')"),
    "death": ({"test_a.py": HEAD + "import os\ndef test_a():\n    if late: os._exit(3)\n"},
              ["test_a.py::test_a"], "the run stopped before the end of this test: no message"),
}


@pytest.mark.parametrize("case", STOPS)
def test_a_suite_that_does_not_even_start(tmp_path, case):
    files, fail, said = STOPS[case]
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    p = doomsdate("scan", "--from", "2026-07-01", "--json", "out.json", "-q", "--", sys.executable, "-m", "pytest",
                    "-q", cwd=str(tmp_path))
    assert p.returncode == 1, p.stderr
    changes = json.loads((tmp_path / "out.json").read_text())["changes"]
    assert [c["test"] for c in changes] == fail
    c = changes[0]
    assert (c["from"][:19], c["confirmed"], c["error"]) == ("2028-03-01T00:00:00", True, said)


def test_names_that_contain_the_date(tmp_path):
    (tmp_path / "test_a.py").write_text(
        "import datetime, pytest\n@pytest.mark.parametrize('d', [datetime.date.today().isoformat()])\n"
        "def test_a(d): pass\ndef test_b(): pass\n")
    p = doomsdate("scan", "-q", "--", sys.executable, "-m", "pytest", "-q", cwd=str(tmp_path))
    assert p.returncode == 0 and "1  behave differently when observed, or do not run at every date" in p.stdout


@pytest.mark.parametrize("lent", [False, True])
def test_a_clock_read_by_another_program_while_files_are_loaded(tmp_path, lent):
    (tmp_path / "test_a.py").write_text(
        "import ctypes.util, platform, subprocess\nctypes.util.find_library('c')\nplatform.architecture()\n"
        "YEAR = int(subprocess.check_output(['date', '+%Y']))\ndef test_a(): assert YEAR < 2030\n")
    (tmp_path / "test_b.py").write_text(("from test_a import YEAR\n" if lent else "YEAR = 0\n") +
                                        "def test_b(): assert YEAR < 2030\n")
    p = doomsdate("scan", "--json", "out.json", "-q", "--", sys.executable, "-m", "pytest", "-q", cwd=str(tmp_path))
    out = json.loads((tmp_path / "out.json").read_text())
    assert p.returncode == 1 and out["never_look_at_the_clock"] == (0 if lent else 1)
    assert len(out["changes"]) == (2 if lent else 1)
    for c in out["changes"]:
        assert c["confirmed"] and c["between"][0] < "2030-01-01T00:00:00" < c["between"][1] < "2030-01-01T00:01:00"


def test_code_that_cannot_be_followed_is_tried_at_round_instants_first(tmp_path):
    (tmp_path / "test_a.py").write_text(
        "import datetime, subprocess, pytest, time\n"
        "YEAR = int(subprocess.check_output(['date', '+%Y']))\n"
        "TODAY = datetime.date.today()\nSAME_DAY = datetime.date(2014, TODAY.month, TODAY.day)\n"
        "@pytest.mark.parametrize('i', range(4))\ndef test_leap(i): time.sleep(0.4)\n"
        "def test_year(): assert YEAR < 2027\n")
    p = doomsdate("scan", "--json", "out.json", "-q", "--from", "2025-07-12", "--", sys.executable, "-m", "pytest",
                    "-q", cwd=str(tmp_path))
    out = json.loads((tmp_path / "out.json").read_text())
    assert p.returncode == 1 and out["runs"]["observe"] < 25
    found = {c["test"].partition("::")[2]: c for c in out["changes"]}
    a, b = found["test_year"]["between"]
    assert "2026-12-31T23:59" < a < "2027-01-01T00:00:00" < b < "2027-01-01T00:01"
    assert all(found[f"test_leap[{i}]"]["from"].startswith(("2028-02-28T23:59", "2028-02-29T00:00")) for i in range(4))
    assert "day is out of range" in found["test_leap[0]"]["error"]


def test_a_failure_that_takes_several_circumstances_at_once(tmp_path):
    (tmp_path / "test_a.py").write_text(
        "import datetime\n"
        "def test_all_at_once():\n"
        "    now = datetime.datetime.now()\n"
        "    seen = [now.month == 6, now.day == 30, now.hour >= 12]\n"
        "    assert not all(seen)\n"
        "def test_others():\n"
        "    now = datetime.datetime.now()\n"
        "    seen = [now.weekday() == 1, now.day == 13, now.hour < 6, now.month > 1]\n"
        "    assert sum(seen) < 4\n")
    p = doomsdate("scan", "--json", "out.json", "-q", "--from", "2026-07-12", "--max-runs", "12", "--",
                    sys.executable, "-m", "pytest", "-q", cwd=str(tmp_path))
    out = json.loads((tmp_path / "out.json").read_text())
    assert p.returncode == 1
    found = {c["test"].partition("::")[2]: c for c in out["changes"]}
    assert found["test_all_at_once"]["from"].startswith(("2027-06-30T11:59:59", "2027-06-30T12:00:00"))
    first = datetime.fromisoformat(found["test_others"]["from"])
    assert (first + timedelta(seconds=1)).strftime("%w %d %H") == "2 13 00"


def test_the_first_night_and_its_end(tmp_path):
    (tmp_path / "test_a.py").write_text(
        "from datetime import datetime, timedelta, timezone\n"
        "from zoneinfo import ZoneInfo\n"
        "ago = lambda a, b: abs(int(round((a - b).total_seconds())))\n"
        "def test_tomorrow():\n"
        "    now = datetime.now(ZoneInfo('UTC'))\n"
        "    day = min(now.day, 31)\n"
        "    then = now.replace(year=now.year + 0, month=now.month, day=day) + timedelta(days=1, hours=23)\n"
        "    day = datetime(*then.date().timetuple()[:3], tzinfo=now.tzinfo)\n"
        "    for limit in (10, 45, 90, 2700, 5400, 79200, 86400):\n"
        "        assert ago(now, day) >= limit\n")
    p = doomsdate("scan", "--json", "out.json", "-q", "--from", "2026-07-12T12:00", "--max-runs", "16", "--",
                    sys.executable, "-m", "pytest", "-q", cwd=str(tmp_path))
    out = json.loads((tmp_path / "out.json").read_text())
    assert p.returncode == 1, p.stderr
    [c] = out["changes"]
    assert c["from"].startswith("2026-07-13T00:00:00") and c["until"].startswith("2026-07-13T01:00:00")
    assert c["exact"] and c["confirmed"] and c["stretches"] > 500


def test_a_failure_by_chance_does_not_hide_a_certain_one(tmp_path):
    (tmp_path / "test_a.py").write_text(
        "import datetime, os\n"
        "def by_chance(name):\n"
        "    with open(name, 'a') as f:\n"
        "        f.write('x')\n"
        "    assert os.path.getsize(name) % 4 != 3\n"
        "def test_both():\n"
        "    assert datetime.date.today() < datetime.date(2028, 5, 5)\n"
        "    by_chance('both')\n"
        "def test_chance():\n"
        "    assert datetime.date.today().year > 2000\n"
        "    by_chance('chance')\n"
        "def test_date():\n"
        "    assert datetime.date.today() < datetime.date(2028, 5, 6)\n")
    p = doomsdate("scan", "--json", "out.json", "-q", "--from", "2026-07-12", "--max-runs", "16", "--",
                    sys.executable, "-m", "pytest", "-q", cwd=str(tmp_path))
    out = json.loads((tmp_path / "out.json").read_text())
    assert p.returncode == 1, p.stderr
    found = {c["test"].partition("::")[2]: c for c in out["changes"]}
    assert set(found) == {"test_both", "test_date"}
    assert all(c["confirmed"] for c in found.values())
    assert found["test_date"]["from"].startswith("2028-05-06T00:00:00")
    assert found["test_both"]["between"][0] < "2028-05-05T00:00:30" and found["test_both"]["from"] >= "2028-05-05"
    assert datetime.fromisoformat(found["test_both"]["from"]) < datetime(2028, 5, 5, 0, 3, tzinfo=timezone.utc)
    assert "test_both" not in str(out["unstable"])


def assert_single_boundary_coverage(data, name):
    """The two date reads can occur at slightly different offsets from test start.

    With one boundary this is the only allowed hole. A positive gap, however
    short, must be reported as partial rather than counted as full coverage.
    """
    change = next(c for c in data["changes"] if c["test"] == name)
    left, right = map(datetime.fromisoformat, change["between"])
    gap = max(0, (right - left) // timedelta(microseconds=1))
    assert gap == change["resolution_us"] and gap < 1_000_000
    if gap:
        assert data["proved_over_whole_period"] == 0
        assert data["largest_gap_us"] == {name: gap}
        assert 0.99999 < data["partially_proved"][name] < 1
        assert not change["boundary_proven"]
    else:
        assert data["proved_over_whole_period"] == 1
        assert not data["largest_gap_us"] and name not in data["partially_proved"]


def test_values_drawn_at_random_prove_nothing_about_others(tmp_path):
    (tmp_path / "test_a.py").write_text(
        "import random\n"
        "from datetime import date, timedelta\n"
        "def later(): return date.today() + timedelta(days=random.randrange(1000))\n"
        "def test_harmless():\n"
        "    assert random.random() < date.today().year\n"
        "def test_drawn():\n"
        "    assert later() < date(2032, 1, 1)\n"
        "def test_same():\n"
        "    random.seed(3)\n"
        "    assert later() < date(2032, 1, 1)\n")
    p = doomsdate("scan", "--json", "out.json", "--from", "2026-07-12", "--max-runs", "16", "--",
                    sys.executable, "-m", "pytest", "-q", cwd=str(tmp_path))
    out = json.loads((tmp_path / "out.json").read_text())
    assert p.returncode == 1, p.stderr
    found = {c["test"].partition("::")[2]: c for c in out["changes"]}
    assert set(found) == {"test_same", "test_drawn"} and all(c["confirmed"] for c in found.values()), p.stdout
    assert found["test_same"]["from"].startswith("2031-05-03T00:00:00") and found["test_same"]["exact"]
    assert "2029-04-06" < found["test_drawn"]["from"] < "2032-01-02", p.stdout  # from some day on, it always fails
    assert {n.partition("::")[2] for n, why in out["sampled_only"].items() if "random" in why or "chance" in why} \
        == {"test_harmless", "test_drawn"}, out
    assert_single_boundary_coverage(out, "test_a.py::test_same")
    assert not out["unstable"], out


def test_generators_compare_between_processes():
    """The hash of a text, or of None before Python 3.12, is not the same from one process to the next."""
    code = ("import random, sys, types\n"
            "sys.modules['numpy.random'] = types.SimpleNamespace(\n"
            "    get_state=lambda: ('MT19937', memoryview(b'1234'), 3, 0, 0.0))\n"
            "from doomsdate.plugin import _dice\n"
            "random.seed(3); print(_dice()); random.random(); print(_dice())\n")
    said = [subprocess.run([sys.executable, "-c", code], env=dict(os.environ, PYTHONHASHSEED=seed), check=True,
                           capture_output=True, text=True).stdout.splitlines() for seed in "12"]
    assert said[0] == said[1] and len(eval(said[0][0])) == 2
    assert said[0][0] != said[0][1]  # and a draw shows


def test_circumstances_that_must_meet(tmp_path):
    (tmp_path / "test_a.py").write_text(
        "import datetime\n"
        "DAYS = [datetime.date(2029, 5, 21), datetime.date(2030, 11, 11), datetime.date(2033, 4, 18)]\n"
        "def test_one_line():\n"
        "    n = datetime.datetime.now()\n"
        "    assert not (n.weekday() == 4 and n.day == 13 and n.month == 6)\n"
        "def test_nested():\n"
        "    n = datetime.datetime.now()\n"
        "    if n.hour == 3:\n"
        "        if n.day == 7:\n"
        "            assert n.year < 2028\n"
        "def test_list():\n"
        "    n = datetime.datetime.now()\n"
        "    assert not (n.hour >= 5 and n.date() in DAYS and n.year == 2033)\n"
        "def test_never():\n"
        "    n = datetime.datetime.now()\n"
        "    assert not (n.month == 2 and n.day == 30)\n")
    p = doomsdate("scan", "--json", "out.json", "--from", "2026-07-01T10:00", "--",
                    sys.executable, "-m", "pytest", "-q", cwd=str(tmp_path))
    out = json.loads((tmp_path / "out.json").read_text())
    found = {c["test"].partition("::")[2]: (c["from"][:16], c["until"][:16], c["exact"], c["confirmed"]) for c in out["changes"]}
    assert found == {"test_one_line": ("2031-06-13T00:00", "2031-06-14T00:00", True, True),
                     "test_nested": ("2028-01-07T03:00", "2028-01-07T04:00", True, True),
                     "test_list": ("2033-04-18T05:00", "2033-04-19T00:00", True, True)}, p.stdout


SHARED = '''
import datetime, time

class TestBox:
    box = {}
    def test_put(self):
        self.box["x"] = time.time()
        assert self.box
    def test_has(self):
        assert self.box["x"] <= time.time(), str(datetime.datetime.now())
        print(datetime.datetime.now())
    def test_get(self):
        assert "x" in self.box
        assert datetime.date.today().year < 2031
    def test_rare(self):
        assert self.box
        n = datetime.datetime.now()
        assert (n.month, n.day) != (2, 29), n

def test_by_itself():
    assert datetime.date.today().year < 2033
'''


def test_tests_that_rely_on_others(tmp_path):
    """Run without the ones before them they fail at any date: nothing to announce."""
    (tmp_path / "test_shared.py").write_text(SHARED, encoding="utf-8")
    p = doomsdate("scan", "--from", "2026-07-01T10:00", "--json", "out.json", "-q", "--",
                    sys.executable, "-B", "-m", "pytest", "-q", cwd=str(tmp_path))
    data = json.loads((tmp_path / "out.json").read_text())
    got = {c["test"].split("::")[-1]: c for c in data["changes"]}
    assert set(got) == {"test_get", "test_rare", "test_by_itself"}, p.stdout
    assert {n: c["from"][:16] for n, c in got.items()} == {
        "test_get": "2031-01-01T00:00", "test_rare": "2028-02-29T00:00", "test_by_itself": "2033-01-01T00:00"}, p.stdout
    assert all(c["confirmed"] for c in got.values()), p.stdout
    assert not data["unstable"]


def test_a_failure_found_by_trial_has_an_end_too(tmp_path):
    """Code that cannot be followed fails for two days: the report must not let one think it lasts."""
    (tmp_path / "test_native.py").write_text('''
import sqlite3
def test_leap():
    d = sqlite3.connect(":memory:").execute("select strftime('%m-%d', 'now')").fetchone()[0]
    assert d != "02-29"
def test_for_good():
    d = sqlite3.connect(":memory:").execute("select strftime('%Y', 'now')").fetchone()[0]
    assert int(d) < 2029
''', encoding="utf-8")
    p = doomsdate("scan", "--from", "2026-07-01T10:00", "--json", "out.json", "-q", "--",
                    sys.executable, "-B", "-m", "pytest", "-q", cwd=str(tmp_path))
    got = {c["test"].split("::")[-1]: c for c in json.loads((tmp_path / "out.json").read_text())["changes"]}
    assert got["test_leap"]["from"].startswith("2028-02-29T00:00") and got["test_leap"]["until"] is None, p.stdout
    assert got["test_leap"]["over_by"] and got["test_leap"]["over_by"] < "2028-03-04", p.stdout
    assert "passed again on 2028-03-0" in p.stdout
    assert got["test_for_good"]["from"].startswith("2029-01-01") and got["test_for_good"]["over_by"] is None


def test_what_follows_the_last_test_does_not_count(tmp_path):
    """A plugin that stamps its report (pytest-cov does) says nothing about the tests."""
    (tmp_path / "conftest.py").write_text('''
import datetime, sqlite3
def pytest_sessionfinish(session):
    sqlite3.connect(":memory:").execute("select ?", (str(datetime.datetime.now()),))
def pytest_unconfigure(config):
    sqlite3.connect(":memory:").execute("select ?", (str(datetime.datetime.now()),))
''')
    (tmp_path / "test_a.py").write_text("import datetime\ndef test_a(): assert datetime.date.today().year < 2030\n")
    doomsdate("scan", "--from", "2026-07-01T10:00", "--json", "out.json", "-q", "--", sys.executable, "-m", "pytest", "-q", cwd=str(tmp_path))
    data = json.loads((tmp_path / "out.json").read_text())
    assert_single_boundary_coverage(data, "test_a.py::test_a")
    assert data["changes"][0]["from"].startswith("2030-01-01T00:00:00")


def test_what_a_plugin_decides_between_tests_counts(tmp_path):
    (tmp_path / "conftest.py").write_text('''
import datetime, pytest
LATE = []
def pytest_runtest_logfinish(nodeid): LATE.append(datetime.date.today().year >= 2031)
@pytest.fixture
def late(): return any(LATE)
''')
    (tmp_path / "test_a.py").write_text("def test_a(): pass\ndef test_b(late): assert not late\n")
    doomsdate("scan", "--from", "2026-07-01T10:00", "--json", "out.json", "-q", "--", sys.executable, "-m", "pytest", "-q", cwd=str(tmp_path))
    data = json.loads((tmp_path / "out.json").read_text())
    assert [(c["test"], c["from"][:19]) for c in data["changes"]] == [("test_a.py::test_b", "2031-01-01T00:00:00")]


def test_a_test_too_slow_to_observe_does_not_stop_the_others(tmp_path):
    (tmp_path / "test_a.py").write_text('''
import datetime
def test_heavy():
    # Trigger the actual observation timeout deterministically. Plain runs
    # have no Doomsdate alarm and must still evaluate the date assertion.
    import signal
    handler = signal.getsignal(signal.SIGALRM)
    if getattr(handler, "__qualname__", "").startswith("Observer._hurry"):
        signal.raise_signal(signal.SIGALRM)
    assert datetime.date.today().year < 2031
def test_light(): assert datetime.date.today().year < 2030
''')
    (tmp_path / "conftest.py").write_text('''
import pytest, time
@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    if call.excinfo: time.sleep(1.5)  # a report may take long to write
    yield
''')
    p = doomsdate("scan", "--from", "2026-07-01T10:00", "--json", "out.json", "-q", "--", sys.executable, "-m", "pytest", "-q", cwd=str(tmp_path))
    data = json.loads((tmp_path / "out.json").read_text())
    got = {c["test"].split("::")[-1]: c for c in data["changes"]}
    assert got["test_light"]["from"].startswith("2030-01-01T00:00:00") and got["test_light"]["exact"], p.stdout + str(data)
    assert got["test_heavy"]["from"].startswith("2031-01-01T00:0"), p.stdout
    assert "takes more than" in data["not_followable"]["test_a.py::test_heavy"]


def test_giving_up_a_slow_test_is_not_a_failure(tmp_path):
    """Following it is only slow on some dates: interrupting it there says nothing about its outcome."""
    (tmp_path / "test_a.py").write_text('''
import datetime
def test_heavy_in_2028():
    today, n = datetime.date.today(), 0
    if today.year == 2028:
        d = datetime.datetime.now()
        for i in range(400_000):
            d += datetime.timedelta(days=i % 2)
            n += d.year > 9000
    assert today < datetime.date(2029, 5, 1)
def test_caught_in_2028():
    today, n = datetime.date.today(), 0
    try:
        if today.year == 2028:
            d = datetime.datetime.now()
            for i in range(400_000):
                d += datetime.timedelta(days=i % 2)
                n += d.year > 9000
    except BaseException:
        pass
''', encoding="utf-8")
    p = doomsdate("scan", "--from", "2026-07-01T10:00", "--json", "out.json", "-q", "--", sys.executable, "-m", "pytest", "-q", cwd=str(tmp_path))
    data = json.loads((tmp_path / "out.json").read_text())
    assert [(c["test"].split("::")[-1], c["from"][:16]) for c in data["changes"]] == [("test_heavy_in_2028", "2029-05-01T00:00")], p.stdout
    assert "takes more than" in data["sampled_only"]["test_a.py::test_caught_in_2028"], p.stdout


def test_midnight_during_a_test(tmp_path):
    """No date shows these: the clock must turn between two of its readings."""
    (tmp_path / "test_race.py").write_text('''
import datetime, time
LOADED = datetime.date.today()
def now():
    time.sleep(0.02)
    return datetime.datetime.now()
def test_same_day():
    assert now().day == now().day
def test_since_loading():
    assert datetime.date.today() == LOADED
def test_same_year():
    assert now().year == now().year
def test_apart():
    noon = datetime.datetime(2026, 7, 1, 12)
    # Delay only the second read. If both sleep, a slow first read on
    # one run may overlap the second read on another and hide the gap.
    morning = datetime.datetime.now() < noon
    assert (now() < noon) == morning
def test_half_day():
    morning = datetime.datetime.now().hour < 12
    assert (now().hour < 12) == morning
def test_harmless():
    assert now().date() <= now().date()
def test_text():
    assert now().strftime("%B") in now().strftime("%d %B")
def test_microseconds_apart():
    a, b = datetime.datetime.now(), datetime.datetime.now()
    assert a <= b and datetime.date.today() == datetime.date.today()
def test_pause():  # the clock stops before midnight, then jumps: no harm by itself
    a = time.time()
    time.sleep(0.02)
    assert 0.015 < time.time() - a < 5 and a // 86400 <= time.time() // 86400
def test_plain():
    assert now().year < 2200
''', encoding="utf-8")
    p = doomsdate("scan", "--from", "2026-07-01T10:00", "--json", "out.json", "-q", "--",
                    sys.executable, "-B", "-m", "pytest", "-q", cwd=str(tmp_path), DOOMSDATE_STRICT="1")
    data = json.loads((tmp_path / "out.json").read_text())
    assert not data["changes"] and p.returncode == 0, p.stdout
    got = {t["test"].split("::")[-1]: t for t in data["fail_when_an_instant_passes_during_the_test"]}
    # The hour predicate flips twice a day. Either boundary can be
    # confirmed first, while test_apart above has exactly one transition.
    assert got["test_half_day"]["seen_at"][:16] in {"2026-07-01T12:00", "2026-07-02T00:00"}, p.stdout
    assert {n: t["seen_at"][:16] for n, t in got.items() if n != "test_half_day"} == {
        "test_same_day": "2026-07-02T00:00", "test_since_loading": "2026-07-02T00:00",
        "test_same_year": "2027-01-01T00:00", "test_apart": "2026-07-01T12:00",
        "test_microseconds_apart": "2026-07-02T00:00", "test_text": "2026-08-01T00:00"}, p.stdout
    assert [n for n, t in got.items() if t["since_loading"]] == ["test_since_loading"]
    assert all(t["line"] and "assert" in t["error"] for t in got.values()), p.stdout
    assert 86000 < got["test_same_day"]["mean_period_seconds"] < 87000


def test_midnight_since_loading_for_what_cannot_be_compared_as_a_date(tmp_path):
    """Two conditions then, one for each reading, and a slit between what they account for."""
    (tmp_path / "test_race.py").write_text('''
import datetime, time
TODAY = str(datetime.date.today()).encode()
time.sleep(1.2)
def test_bytes():
    time.sleep(0.01)
    assert str(datetime.date.today()).encode() == TODAY
''', encoding="utf-8")
    p = doomsdate("scan", "--from", "2026-07-01T10:00", "--json", "out.json", "-q", "--",
                    sys.executable, "-B", "-m", "pytest", "-q", cwd=str(tmp_path))
    data = json.loads((tmp_path / "out.json").read_text())
    got = data["fail_when_an_instant_passes_during_the_test"]
    assert not data["changes"] and len(got) == 1, p.stdout
    assert got[0]["since_loading"] and got[0]["seen_at"].startswith("2026-07-0") and "T00:00:00" in got[0]["seen_at"]
    assert 1.2 < got[0]["width_seconds"] < 15 and 80000 < got[0]["mean_period_seconds"] < 1e6, p.stdout
