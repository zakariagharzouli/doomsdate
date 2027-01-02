"""Replays of the 0.2.0 false clean and missing observations."""

import json
import os
import subprocess
import sys
import tomllib
import venv
from pathlib import Path

import pytest

from doomsdate.cli import main
from doomsdate.gate import evaluate

ROOT = Path(__file__).resolve().parents[1]
START = ["--from", "2026-07-01"]
DATES = [*START, "--at", "2030-07-01"]
pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux process clock")


def run(*args):
    status = main(["check", "--json", "out.json", *args])
    return status, json.loads(Path("out.json").read_text())


def repository(path):
    def git(*args):
        subprocess.run(["git", *args], check=True)

    git("init", "-qb", "main")
    Path("tests").mkdir()
    Path("tests/test_day.py").write_text("import calexample\ndef test_expiry(): assert calexample.valid()\n")
    package = path / "calexample"
    package.mkdir(parents=True)
    source = package / "__init__.py"
    source.write_text("def valid(): return True\n")
    git("add", "tests", str(source))
    git("-c", "user.name=Tests", "-c", "user.email=t@example.org", "commit", "-qm", "reference")
    source.write_text("from datetime import date\ndef valid(): return date.today().year < 2030\n")


@pytest.mark.parametrize("layout", ["src", "."])
@pytest.mark.parametrize("script", [False, True])
def test_editable_reference(tmp_path, monkeypatch, layout, script):
    monkeypatch.chdir(tmp_path)
    root = tmp_path / layout
    repository(root)
    # Model the path added by an editable install without downloading a build backend.
    monkeypatch.setenv("PYTHONPATH", str(root))
    runner = [str(Path(sys.executable).with_name("pytest"))] if script else [sys.executable, "-m", "pytest"]
    code, report = run(*DATES, "--against", "main", "--", *runner)
    assert (code, report["verdict"]) == (1, "regression")
    assert [f["status"] for f in report["findings"]] == ["new"]
    assert set(report["reference_observations"][-1]["outcomes"].values()) == {"passed"}


def test_reference_cannot_silently_load_foreign_code(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    repository(Path("src"))
    # A startup hook can pre-import candidate code before pytest changes its path.
    hook = tmp_path.parent / (tmp_path.name + "_hooks")
    hook.mkdir()
    (hook / "sitecustomize.py").write_text(
        f"import sys\nsys.path.insert(0, {str(tmp_path / 'src')!r})\nimport calexample\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(hook))
    code, report = run(*DATES, "--against", "main")
    assert (code, report["verdict"]) == (3, "inconclusive")
    assert "checkout" in " ".join(report["reasons"])
    assert not any(f["status"] == "known" for f in report["findings"])


SKIPS = """import pytest
@pytest.mark.skip(reason='optional')
def test_skip(): pass
@pytest.mark.xfail
def test_xfail(): assert False
def test_ok(): pass
"""


def test_consistent_skips_are_visible(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("test_optional.py").write_text(SKIPS)
    code, report = run(*DATES)
    assert (code, report["verdict"]) == (0, "clean")
    assert len(report["skipped"]) == 2 and not report["reasons"]
    assert evaluate(report, report)["verdict"] == "clean"
    report["observations"][1]["outcomes"][report["skipped"][0]] = "passed"
    assert evaluate(report)["verdict"] == "inconclusive"


def test_action_skips(tmp_path):
    (tmp_path / "test_optional.py").write_text(SKIPS)
    env = dict(
        os.environ,
        DD_MODE="check",
        DD_ADAPTER="pytest",
        DD_AGAINST="",
        DD_MAX_LAUNCHES="24",
        DD_BUDGET_SECONDS="60",
        DD_FROM="2026-07-01",
        DOOMSDATE_ACTION_COMMAND="python -m pytest",
        DOOMSDATE_ACTION_YEARS="10",
        DOOMSDATE_ACTION_FAIL="false",
        GITHUB_OUTPUT=str(tmp_path / "out"),
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
        RUNNER_TEMP=str(tmp_path),
        PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
    )
    subprocess.run(["bash", str(ROOT / ".github/scan.sh")], cwd=tmp_path, env=env, check=True)
    assert "verdict=clean" in (tmp_path / "out").read_text()


@pytest.mark.parametrize("phase", ["collection", "setup", "teardown"])
def test_pytest_failure_phase(tmp_path, monkeypatch, phase):
    monkeypatch.chdir(tmp_path)
    error = "if date.today().year == 2030: raise ValueError('expired')"
    if phase == "collection":
        body = error + "\ndef test_expiry(): pass"
    else:
        body = "@pytest.fixture\ndef prepared():\n"
        if phase == "teardown":
            body += "    yield\n"
        body += f"    {error}\ndef test_expiry(prepared): pass"
    Path("test_clock.py").write_text("from datetime import date\nimport pytest\n" + body + "\n")
    Path("test_ok.py").write_text("def test_ok(): pass\n")
    code, report = run(*DATES, "--at", "2031-07-01")
    assert (code, report["verdict"]) == (1, "regression")
    (failure,) = report["findings"]
    assert failure["date"].startswith("2030-07-01") and failure["status"] == "confirmed"
    assert "test_clock" in failure["test"] and failure["phase"] == phase
    assert report["launches"] == 6 and report["incomplete"] is None
    assert evaluate(report, report)["verdict"] == "clean"


def test_decade_is_sampled_to_the_end(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    Path("test_clock.py").write_text(
        "from datetime import date\ndef test_limit(): assert date.today().year != 2030"
    )
    code, report = run(*START)
    assert code == 1
    assert report["findings"][0]["date"].startswith("2030-")
    assert report["observations"][-1]["date"].startswith("2036-06")
    assert "2036-06" in capsys.readouterr().out
    assert report["launches"] == 24


def test_signature(capsys):
    for filename in ("README.md", "README.fr.md"):
        assert "Residual Labs" in (ROOT / filename).read_text()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert any("Residual Labs" in author["name"] for author in project["authors"])
    with pytest.raises(SystemExit):
        main(["--help"])
    assert "Residual Labs" in capsys.readouterr().out


def test_relative_venv_runner_survives_checkout(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    repository(Path("src"))
    # CI can run under a system interpreter with no pyvenv.cfg. Create a
    # real venv and reuse the test runner's pytest without installing it.
    venv.EnvBuilder(symlinks=True, with_pip=False).create(".venv")
    monkeypatch.setenv("PYTHONPATH", str(Path(pytest.__file__).resolve().parents[1]))
    code, report = run(*DATES, "--against", "main", "--", ".venv/bin/python", "-m", "pytest")
    assert code == 1
    assert [f["status"] for f in report["findings"]] == ["new"]


def test_new_collection_failure_before_project_import(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    repository(Path("src"))
    test = Path("tests/test_day.py")
    test.write_text(
        "import datetime\nif datetime.date.today().year == 2030: raise ValueError\n" + test.read_text()
    )
    code, report = run(*DATES, "--against", "main")
    assert code == 1
    assert [(f["status"], f["phase"]) for f in report["findings"]] == [("new", "collection")]


def test_module_skip_is_distinct_from_empty_suite(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = Path("test_extra.py")
    path.write_text("import pytest\npytest.skip('optional dependency unavailable', allow_module_level=True)")
    code, report = run(*DATES)
    assert code == 0 and report["skipped"] == ["test_extra.py::[collection]"]
    path.write_text("# no tests collected\n")
    code, report = run(*DATES)
    assert code == 3 and not report["skipped"]
