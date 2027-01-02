"""Contract tests for the shared runner and the sampled gate."""

import json
import os
import shutil
import subprocess
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import pytest

from doomsdate.adapters import junit, observe
from doomsdate.cli import main
from doomsdate.gate import SCHEMA, evaluate, schedule
from doomsdate.runner import DAY, HOUR, Budget, Exhausted, when
from doomsdate.scan import Change, Report, Scanner, Seen
from doomsdate.scan import Test as Case
from doomsdate.spans import Spans

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux process clock")
NODE = shutil.which("node")
DATES = ["--from", "2028-02-28T12:00", "--at", "2028-02-29T12:00", "--at", "2028-03-01T12:00"]
JS = """const test = require('node:test');
test('calendar', () => {
    const date = new Date();
    if (date.getUTCDate() === 29) throw Error('leap');
});
"""


def snapshot(*states):
    plan = list(range(1, len(states) + 1))
    rows = [
        {"at": i, "readings_ms": [1, 1], "verified": True, "outcomes": {"case": outcome}}
        for i, outcome in zip(plan, states)
    ]
    return {
        "schema": SCHEMA,
        "command": ["node"],
        "adapter": "node",
        "runtime": "24",
        "zone": "UTC",
        "plan": plan,
        "incomplete": None,
        "observations": rows,
    }


def test_second_episode_and_stable_ids():
    old = snapshot("passed", "failed", "passed", "passed")
    new = snapshot("passed", "failed", "passed", "failed")
    result = evaluate(new, old)
    assert result["verdict"] == "regression"
    assert [f["status"] for f in result["findings"]] == ["known", "new"]
    assert evaluate(new, new)["verdict"] == "clean"
    assert evaluate(old)["findings"][0]["id"] == result["findings"][0]["id"]


@pytest.mark.parametrize("bad", ["skipped", "unstable", None])
def test_abstain(bad):
    candidate = snapshot("passed", bad)
    assert evaluate(candidate)["verdict"] == "inconclusive"
    assert evaluate(snapshot("passed", "failed"), candidate)["verdict"] == "inconclusive"


def test_mismatched_metadata():
    data = snapshot("passed", "passed")
    with pytest.raises(ValueError):
        evaluate(data, dict(data, zone="Europe/Paris"))
    other = deepcopy(data)
    other["observations"].pop()
    assert evaluate(other, data)["verdict"] == "inconclusive"


@pytest.mark.parametrize(
    "xml",
    [
        "<testsuites/>",
        "<bogus/>",
        '<testsuite><testcase name="a"/><testcase name="a"/></testsuite>',
        '<testsuite><testcase name="x"><error/></testcase></testsuite>',
    ],
)
def test_invalid_xml(tmp_path, xml):
    path = tmp_path / "x"
    path.write_text(xml)
    with pytest.raises(ValueError):
        junit(path, tmp_path)


def test_coverage_and_confirmations(tmp_path):
    scanner = Scanner(["pytest"], keep=str(tmp_path))
    scanner.lo, scanner.hi = 0, DAY
    spans = Spans([(0, DAY - HOUR // 2)])
    case = Case("a", "passed", covered=spans)
    case.seen.append(Seen(0, "failed", "", spans, [{}], []))
    scanner.tests["a"] = case
    change = Change("a", 1, None, "passed", "failed", False)
    report = Report(scanner, [change])
    assert not report.proved and not report.will_fail
    assert report.as_json()["largest_gap_us"] == {"a": HOUR // 2}
    assert len(report.windows()["a"]) == 1
    change.confirmed = True
    assert report.will_fail
    change.before = "skipped"
    assert not report.will_fail


@pytest.mark.parametrize("zone", ["UTC", "Europe/Paris", "Asia/Kolkata"])
def test_calendar(local_zone, zone):
    local_zone(zone)
    points = schedule(datetime(2027, 1, 1), 2, 8, [])
    assert any(when(p).date().isoformat() == "2028-02-29" for p in points)


def test_time_limit(tmp_path):
    with pytest.raises(Exhausted):
        Budget(seconds=0.05).execute(
            [sys.executable, "-c", "import time;time.sleep(5)"], tmp_path, os.environ, subprocess.DEVNULL
        )


def test_pytest_adapter(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("test_example.py").write_text(
        "import datetime\ndef test_day(): assert datetime.date.today().day != 29\n"
    )
    assert main(["check", *DATES, "--json", "result.json"]) == 1
    data = json.loads(Path("result.json").read_text())
    assert data["launches"] == 6 and len(data["findings"]) == 1
    assert main(["check", "--baseline", "result.json"]) == 0
    assert main(["check", *DATES, "--max-launches", "1", "--json", "short.json"]) == 3
    assert json.loads(Path("short.json").read_text())["launches"] == 1
    assert (
        main(["scan", "--max-launches", "1", "--json", "scan.json", "--", sys.executable, "-m", "pytest"])
        == 3
    )
    assert json.loads(Path("scan.json").read_text())["launches"] == 1


@pytest.mark.skipif(not NODE, reason="Node required")
def test_node_worktree_and_diff(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TZ", "UTC")

    def git(*args):
        return subprocess.check_output(["git", *args], text=True)

    git("init", "-q")
    path = Path("calendar.test.cjs")
    path.write_text(JS.replace("=== 29", "=== 32"))
    git("add", path.name)
    git("-c", "user.name=Tests", "-c", "user.email=test@example.com", "commit", "-qm", "reference")
    path.write_text(JS)
    args = ["check", "--adapter", "node", *DATES, "--against", "HEAD", "--json", "out.json"]
    assert main(args) == 1
    data = json.loads(Path("out.json").read_text())
    assert data["launches"] == 12 and len(data["findings"]) == 1
    assert data["findings"][0]["status"] == "new"
    assert not data["findings"][0]["exact"]
    assert git("worktree", "list").count("\n") == 1 and path.read_text() == JS
    assert main(["diff", "out.json", "out.json"]) == 0


@pytest.mark.skipif(not NODE, reason="Node required")
def test_reject_real_clock(tmp_path, monkeypatch):
    (tmp_path / "a.test.cjs").write_text(JS)
    monkeypatch.setattr("doomsdate.adapters.shim.environment", lambda env, *args: env)
    with pytest.raises(ValueError, match="clock verification"):
        observe(["node", "--test"], "node", tmp_path, 0, Budget())


@pytest.mark.skipif(not NODE, reason="Node required")
def test_action_auto_calendar(tmp_path):
    script = Path(__file__).resolve().parents[1] / ".github" / "scan.sh"
    (tmp_path / "date test.cjs").write_text(
        JS.replace("date.getUTCDate() === 29", "date.getUTCMonth() === 1 && date.getUTCDate() === 29")
    )
    env = dict(
        os.environ,
        TZ="UTC",
        DD_MODE="check",
        DD_ADAPTER="node",
        DD_AGAINST="",
        DD_MAX_LAUNCHES="24",
        DD_BUDGET_SECONDS="60",
        DD_FROM="2027-01-01",
        DOOMSDATE_ACTION_COMMAND='node --test "date test.cjs"',
        DOOMSDATE_ACTION_YEARS="3",
        DOOMSDATE_ACTION_FAIL="false",
        GITHUB_OUTPUT=str(tmp_path / "output"),
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
        RUNNER_TEMP=str(tmp_path),
        PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
    )
    subprocess.run(["bash", str(script)], env=env, cwd=tmp_path, check=True)
    outputs = dict(line.split("=", 1) for line in (tmp_path / "output").read_text().splitlines())
    assert outputs["verdict"] == "regression" and outputs["will-fail"] == "true"
    result = json.loads(Path(outputs["report"]).read_text())
    assert result["launches"] == 24
    assert result["findings"][0]["date"].startswith("2028-02-29")


def test_mixed_regressions_and_budget():
    data = snapshot("passed", "failed", "passed")
    data["incomplete"] = "time budget exhausted"
    data["observations"].pop()
    result = evaluate(data)
    assert result["verdict"] == "regression"
    assert "time budget exhausted" in result["reasons"]


def test_bad_input_and_replay_order(tmp_path):
    data = snapshot("passed", "failed")
    data["observations"].reverse()
    with pytest.raises(ValueError):
        evaluate(data)
    path = tmp_path / "bad.json"
    path.write_text("{}")
    assert main(["diff", str(path), str(path)]) == 2


def test_separated_windows(tmp_path):
    scanner = Scanner(["pytest"], keep=str(tmp_path))
    scanner.lo, scanner.hi = 0, DAY
    case = Case("a", "passed")
    for start in [0, 10, 1000]:
        case.seen.append(Seen(start, "failed", "", Spans([(start, start + 10)]), [], []))
    scanner.tests["a"] = case
    assert len(Report(scanner, []).windows()["a"]) == 2
