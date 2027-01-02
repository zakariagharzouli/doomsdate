"""Experimental, sampled adapters. Test commands and reports must be trusted."""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from xml.etree import ElementTree as ET

from . import shim
from .runner import Budget

# Run in each node:test child, before the test file. The parent alone cannot
# establish whether the child received the virtual clock.
NODE = """
const fs = require('node:fs');
if (process.env.NODE_TEST_CONTEXT) {
  fs.appendFileSync(process.env.DD_PROBE,
    JSON.stringify([Date.now(), new Date().getTime()]) + '\\n');
}
"""
PYTEST = """
import os, time, json
def pytest_sessionstart(session):
    with open(os.environ['DD_PROBE'], 'a') as f:
        print(json.dumps([time.time_ns() // 1000000]), file=f)
"""


def junit(path: Path, cwd: Path) -> dict[str, str]:
    """Use suite ancestry and project-relative paths; never overwrite collisions."""
    root = ET.parse(path).getroot()
    if root.tag not in ("testsuite", "testsuites"):
        raise ValueError("expected JUnit XML")
    cases = {}

    def visit(node, suites):
        if node.tag == "testsuite":
            suites = [*suites, node.get("name", "")]
        if node.tag == "testcase":
            file = node.get("file", "")
            if os.path.isabs(file):
                file = os.path.relpath(file, cwd)
            name = node.get("name")
            if not name:
                raise ValueError("unnamed JUnit case")
            key = "::".join(filter(None, (file, *suites, node.get("classname"), name)))
            if key in cases:
                raise ValueError(f"ambiguous JUnit identity: {key}")
            tags = {c.tag for c in node}
            if "error" in tags:
                raise ValueError(f"test infrastructure error: {key}")
            cases[key] = (
                "skipped"
                if "skipped" in tags or node.get("status") == "notrun"
                else "failed"
                if "failure" in tags
                else "passed"
            )
        else:
            for child in node:
                if child.tag in ("testsuites", "testsuite", "testcase"):
                    visit(child, suites)

    visit(root, [])
    if not cases:
        raise ValueError("empty JUnit report")
    return cases


def observe(command: list[str], adapter: str, cwd: Path, at: int, budget: Budget):
    lib = shim.build()
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        xml, probe = tmp / "report.xml", tmp / "clock"
        env = dict(os.environ, DD_PROBE=str(probe))
        if adapter == "node":
            if "--test" not in command:
                raise ValueError("expected node --test [files]")
            hook = tmp / "clock.cjs"
            hook.write_text(NODE)
            args = [
                command[0],
                "--require",
                str(hook),
                "--test-reporter=junit",
                "--test-reporter-destination=" + str(xml),
                *command[1:],
            ]
        else:
            (tmp / "dd_clock_plugin.py").write_text(PYTEST)
            env["PYTHONPATH"] = os.pathsep.join(filter(None, (folder, env.get("PYTHONPATH"))))
            args = [*command, "-p", "dd_clock_plugin", "--junitxml=" + str(xml)]
        now = time.time_ns()
        env = shim.environment(env, at - now // 1000, now, lib)
        began = time.monotonic_ns()
        with (tmp / "log").open("wb") as log:
            code = budget.execute(args, cwd, env, log, timeout=300)
        elapsed = (time.monotonic_ns() - began) // 1_000_000
        if code not in (0, 1) or not xml.exists() or not probe.exists():
            raise ValueError(f"{adapter} did not produce both clock evidence and JUnit (exit {code})")
        readings = [v for line in probe.read_text().splitlines() for v in json.loads(line)]
        if not readings or any(not -100 <= x - at // 1000 <= elapsed + 100 for x in readings):
            raise ValueError("clock verification failed")
        cases = junit(xml, cwd)
        if bool(code) != ("failed" in cases.values()):
            raise ValueError("JUnit and runner exit code disagree")
        return cases, readings
