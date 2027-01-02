"""Standalone pytest plugin copied into the target interpreter's import path."""

import json
import os
import sys
import time
from pathlib import Path

PROBE = Path(os.environ["DD_PROBE"])
ROOT = Path.cwd().resolve()
FOREIGN = os.environ.get("DD_OTHER_TREE")
problems = set()
modules = set()
files = set()
cases = {}
collections = {}
started = set()


def packages(root):
    """Import names provided by common source and flat layouts."""
    for folder in (root, root / "src"):
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            if path.name in {"src", "tests", "test", "conftest.py", "setup.py", "__pycache__"}:
                continue
            if path.is_file() and path.suffix == ".py" and not path.name.startswith("test_"):
                yield path.stem
            elif path.name.isidentifier() and (path / "__init__.py").is_file():
                yield path.name


if FOREIGN:
    other = Path(FOREIGN)
    if ROOT != Path(os.environ["DD_CHECKOUT"]).resolve():
        problems.add("pytest started outside the expected checkout")
    names = set(packages(ROOT)) | set(packages(other))


def verify_imports():
    # .pth files, editable import finders and preloaded plugins can bypass
    # sys.path priority. Check the modules pytest actually has in memory.
    if not FOREIGN:
        return
    for name, module in tuple(sys.modules.items()):
        source = getattr(module, "__file__", None)
        # A venv inside the working tree may supply the pytest console script.
        if not isinstance(source, str):
            continue
        if name == "__main__" and source == sys.argv[0] and Path(source).name in {"pytest", "py.test"}:
            continue
        local = name.partition(".")[0] in names
        if not local and not source.startswith(str(other)):
            continue
        path = Path(source).resolve()
        if path.is_relative_to(ROOT) and "site-packages" not in path.relative_to(ROOT).parts:
            if local:
                modules.add(name)
        elif local or (path.is_relative_to(other) and "site-packages" not in path.parts):
            problems.add(f"{name} imported from outside checkout: {path}")


def pytest_sessionstart(session):
    with PROBE.open("a") as out:
        print(json.dumps([time.time_ns() // 1000000]), file=out)
    global rootdir
    rootdir = Path(session.config.rootpath)
    verify_imports()


def pytest_collection_finish(session):
    if FOREIGN:
        for item in session.items:
            path = Path(item.path).resolve()
            if path.is_relative_to(ROOT):
                files.add(str(path.relative_to(ROOT)))
            else:
                problems.add(f"test from outside checkout: {path}")
        verify_imports()


def pytest_collectreport(report):
    # A module can pass collection at one date and fail before it creates any
    # test items at another. Record positive evidence on both sides.
    node = report.nodeid
    if not node or "::" in node:
        return
    path = (rootdir / node).resolve()
    if not path.is_file() and not report.failed:
        return
    collections[node] = report.outcome
    if FOREIGN:
        if path.is_relative_to(ROOT):
            files.add(str(path.relative_to(ROOT)))
        else:
            problems.add(f"collection outside checkout: {path}")


def pytest_runtest_logreport(report):
    key = report.nodeid
    if report.when == "setup":
        if key in started:
            problems.add(f"ambiguous pytest identity: {key}")
        started.add(key)
    if report.failed:
        cases[key] = "failed" if report.when == "call" else "failed:" + report.when
    elif report.skipped:
        cases.setdefault(key, "skipped")
    elif report.when == "call":
        cases.setdefault(key, "xpassed" if hasattr(report, "wasxfail") else "passed")


def pytest_sessionfinish(session):
    for item in session.items:
        cases.setdefault(item.nodeid, "missing")

    if FOREIGN:
        verify_imports()
        # A candidate file may itself fail before the first project import.
        # Still require positive evidence on the reference checkout.
        failed_early = ROOT == other and "failed" in collections.values()
        if not files or (names and not modules and not failed_early):
            problems.add("cannot verify checkout imports or test paths")
    PROBE.with_name("pytest.json").write_text(
        json.dumps(
            {
                "cases": cases,
                "collections": collections,
                "problems": sorted(problems),
            }
        )
    )
