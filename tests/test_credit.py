import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from doomsdate import __version__

EXPECTED = (
    f"Scanned with doomsdate {__version__}, a free tool by Residual Labs · "
    "https://residual-labs.fr/en/doomsdate"
)

SRC = str(Path(__file__).resolve().parents[1] / "src")


def doomsdate(*args, cwd):
    env = dict(os.environ, PYTHONPATH=SRC, TZ="UTC")
    return subprocess.run(
        [sys.executable, "-m", "doomsdate", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("mode", [["scan", "--years", "1"], ["check", "--samples", "2"]])
def test_the_report_names_the_tool_unless_told_not_to(tmp_path, mode):
    (tmp_path / "test_x.py").write_text("def test_x(): pass\n")
    run = ["--", sys.executable, "-m", "pytest", "-q"]
    r = doomsdate(*mode, *run, cwd=tmp_path)
    last = r.stdout.rstrip().split("\n")[-1]
    assert r.returncode == 0 and last == EXPECTED and r.stdout.count(EXPECTED) == 1
    r = doomsdate(*mode, "--no-credit", *run, cwd=tmp_path)
    assert r.returncode == 0 and "Residual Labs" not in r.stdout
    r = doomsdate(*mode, "--json", "-", *run, cwd=tmp_path)
    assert r.returncode == 0 and isinstance(json.loads(r.stdout), dict) and "Residual Labs" not in r.stdout


def test_diff_credit_and_json(tmp_path):
    from doomsdate.gate import SCHEMA

    rows = [
        {"at": t, "verified": True, "readings_ms": [0, 0], "outcomes": {"case": "passed"}} for t in (1, 2)
    ]
    report = {
        "schema": SCHEMA,
        "adapter": "pytest",
        "runtime": "Python",
        "command": ["pytest"],
        "zone": "UTC",
        "plan": [1, 2],
        "observations": rows,
        "incomplete": None,
    }
    (tmp_path / "base.json").write_text(json.dumps(report))
    args = ["diff", "base.json", "base.json"]
    run = doomsdate(*args, "--json", "diff.json", cwd=tmp_path)
    assert run.returncode == 0 and run.stdout.splitlines()[-1] == EXPECTED
    assert "Residual Labs" not in (tmp_path / "diff.json").read_text()
    run = doomsdate(*args, "--no-credit", cwd=tmp_path)
    assert run.returncode == 0 and "Residual Labs" not in run.stdout
    run = doomsdate(*args, "--json", "-", cwd=tmp_path)
    assert json.loads(run.stdout)["verdict"] == "clean" and "Residual Labs" not in run.stdout


@pytest.mark.parametrize("credit", ["true", "false"])
def test_action_summary_credit(tmp_path, credit):
    (tmp_path / "test_ok.py").write_text("def test_ok(): pass\n")
    root = Path(__file__).resolve().parents[1]
    env = dict(
        os.environ,
        TZ="UTC",
        DD_MODE="check",
        DD_ADAPTER="pytest",
        DD_FROM="2026-07-01",
        DD_AGAINST="",
        DD_BUDGET_SECONDS="60",
        DD_MAX_LAUNCHES="8",
        DOOMSDATE_ACTION_YEARS="0.0001",
        DOOMSDATE_ACTION_COMMAND="python -m pytest -q",
        DOOMSDATE_ACTION_CREDIT=credit,
        DOOMSDATE_ACTION_FAIL="false",
        GITHUB_OUTPUT=str(tmp_path / "output"),
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
        RUNNER_TEMP=str(tmp_path),
        PYTHONPATH=SRC,
        PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
    )
    run = subprocess.run(
        ["bash", str(root / ".github/scan.sh")],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    expected = (
        "Scanned with [doomsdate](https://residual-labs.fr/en/doomsdate), "
        "a free tool by [Residual Labs](https://residual-labs.fr)."
    )
    summary = (tmp_path / "summary").read_text()
    assert "Residual Labs" not in run.stdout
    if credit == "true":
        assert summary.rstrip().endswith(expected) and summary.count("Residual Labs") == 1
    else:
        assert "Residual Labs" not in summary
    path = dict(line.split("=", 1) for line in (tmp_path / "output").read_text().splitlines())["report"]
    assert "Residual Labs" not in Path(path).read_text()
