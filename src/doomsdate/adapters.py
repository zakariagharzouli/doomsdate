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


# Jest executes this in each test environment. Vitest loads it via the
# worker's --execArgv. Neither launcher process is sufficient evidence.
WORKER = r"""
const fs = require('node:fs');
fs.appendFileSync(process.env.DD_PROBE, JSON.stringify([Date.now(), new Date().getTime()]) + '\n');
"""

JAVA = """
import java.nio.file.*;
class ClockProbe {
    public static void main(String[] args) throws Exception {
        Files.writeString(Path.of(System.getenv("DD_PROBE")), "[" + System.currentTimeMillis() + "]");
        org.junit.platform.console.ConsoleLauncher.main(args);
    }
}
"""


def jest_results(path, cwd):
    data = json.loads(path.read_text())
    cases = {}
    for suite in data["testResults"]:
        if not suite["assertionResults"]:
            raise ValueError("Jest suite failed to load or contained no tests")
        for case in suite["assertionResults"]:
            name = os.path.relpath(suite["name"], cwd) + "::" + case["fullName"]
            if name in cases:
                raise ValueError("ambiguous Jest identity: " + name)
            status = case["status"]
            cases[name] = status if status in ("passed", "failed") else "skipped"
    if not cases or len(cases) != data["numTotalTests"]:
        raise ValueError("incomplete Jest results")
    return cases


def java_results(folder, cwd):
    cases = {}
    for path in sorted(folder.glob("TEST-*.xml")):
        # JUnit Console writes an empty file per unused engine.
        root = ET.parse(path).getroot()
        if root.get("tests") == "0" and not root.findall(".//testcase"):
            continue
        found = junit(path, cwd)
        if cases.keys() & found.keys():
            raise ValueError("duplicate JUnit cases across engines")
        cases.update(found)
    if not cases:
        raise ValueError("no JUnit cases")
    return cases


def prepare(command, adapter, tmp, env, xml, cwd):
    hook = tmp / "clock.cjs"
    if adapter == "node":
        if "--test" not in command:
            raise ValueError("expected node --test [files]")
        hook.write_text(NODE)
        return [
            command[0],
            "--require",
            str(hook),
            "--test-reporter=junit",
            "--test-reporter-destination=" + str(xml),
            *command[1:],
        ]
    if adapter == "pytest":
        plugin = Path(__file__).with_name("_check_pytest.py")
        (tmp / "dd_clock_plugin.py").write_bytes(plugin.read_bytes())
        paths = [str(tmp)]
        if env.get("DD_OTHER_TREE"):
            paths.extend([str(cwd / "src"), str(cwd)])
        for entry in env.get("PYTHONPATH", "").split(os.pathsep):
            if env.get("DD_OTHER_TREE") and Path(entry).resolve().is_relative_to(env["DD_OTHER_TREE"]):
                continue
            paths.append(entry)
        env["PYTHONPATH"] = os.pathsep.join(filter(None, paths))
        return [*command, "-p", "dd_clock_plugin", "--continue-on-collection-errors"]
    if adapter == "junit":
        if len(command) < 4 or command[1] != "-jar" or command[3] != "execute":
            raise ValueError("expected java -jar junit-platform-console-standalone.jar execute ...")
        launcher = tmp / "ClockProbe.java"
        launcher.write_text(JAVA)
        return [command[0], "-cp", command[2], str(launcher), *command[3:], "--reports-dir=" + str(tmp)]
    hook.write_text(WORKER)
    if adapter == "jest":
        return [
            *command,
            "--setupFilesAfterEnv=" + str(hook),
            "--runInBand",
            "--json",
            "--outputFile=" + str(xml),
        ]
    if adapter == "vitest":
        return [
            *command,
            "--run",
            "--pool=forks",
            "--execArgv=--require=" + str(hook),
            "--reporter=junit",
            "--outputFile=" + str(xml),
        ]
    raise ValueError("unknown test adapter")


def observe(command: list[str], adapter: str, cwd: Path, at: int, budget: Budget, *, other_tree=None):
    lib = shim.build()
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        xml, probe = tmp / "report.xml", tmp / "clock"
        env = dict(os.environ, DD_PROBE=str(probe))
        env.pop("DD_OTHER_TREE", None)
        if adapter == "pytest" and other_tree is not None:
            env["DD_OTHER_TREE"] = str(other_tree)
            env["DD_CHECKOUT"] = str(cwd)
        args = prepare(command, adapter, tmp, env, xml, cwd)
        now = time.time_ns()
        env = shim.environment(env, at - now // 1000, now, lib)
        began = time.monotonic_ns()
        with (tmp / "log").open("wb") as log:
            code = budget.execute(args, cwd, env, log, timeout=300)
        elapsed = (time.monotonic_ns() - began) // 1_000_000
        accepted_codes = (0, 1, 5) if adapter == "pytest" else (0, 1)
        if (
            code not in accepted_codes
            or not probe.exists()
            or (adapter not in ("junit", "pytest") and not xml.exists())
        ):
            tail = (tmp / "log").read_text(errors="replace")[-500:]
            raise ValueError(f"{adapter} missing clock or results (exit {code}) {tail}")
        readings = [v for line in probe.read_text().splitlines() for v in json.loads(line)]
        if not readings or any(not -100 <= x - at // 1000 <= elapsed + 100 for x in readings):
            raise ValueError("clock verification failed")
        if adapter == "pytest":
            evidence = tmp / "pytest.json"
            if not evidence.exists():
                raise ValueError("missing pytest results or checkout evidence")
            result = json.loads(evidence.read_text())
            if result["problems"]:
                raise ValueError("; ".join(result["problems"]))
            cases = result["cases"]
            if code == 5:
                # A module-level pytest.skip also exits NO_TESTS_COLLECTED.
                if cases or set(result["collections"].values()) != {"skipped"}:
                    raise ValueError("no pytest tests were collected")
                code = 0
            for name, value in result["collections"].items():
                key = name + "::[collection]"
                if key in cases:
                    raise ValueError(f"ambiguous pytest identity: {key}")
                cases[key] = "failed:collection" if value == "failed" else value
        elif adapter == "junit":
            cases = java_results(tmp, cwd)
        elif adapter == "jest":
            cases = jest_results(xml, cwd)
        else:
            cases = junit(xml, cwd)
        if not cases or bool(code) != any(v.startswith("failed") for v in cases.values()):
            raise ValueError("test results and runner exit code disagree")
        return cases, readings
