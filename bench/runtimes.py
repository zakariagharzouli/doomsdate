"""Cross-runner acceptance checks. See docs/release-0.3.md for dependencies."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# Separate from the release fixture. The three libraries have their own
# local date arithmetic and should agree across DST and leap days.
CONTROL = """
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {addDays, formatISO} = require('date-fns');
const {DateTime} = require('luxon');
const dayjs = require('dayjs');
test('next local day', () => {
    const d = new Date();
    const next = new Date(d.getFullYear(), d.getMonth(), d.getDate()+1, 12);
    const expected = [next.getFullYear(), String(next.getMonth()+1).padStart(2,'0'),
                      String(next.getDate()).padStart(2,'0')].join('-');
    assert.equal(formatISO(addDays(d, 1), {representation:'date'}), expected);
    assert.equal(dayjs(d).add(1,'day').format('YYYY-MM-DD'), expected);
    assert.equal(DateTime.fromJSDate(d).plus({days:1}).toISODate(), expected);
});
"""
JS = """
test('expiry', () => {
    expect(Date.now() + 60 * 1000 < Date.UTC(2031, 0, 1)).toBe(true);
});
test('control', () => expect(new Date().getTime()).toBeGreaterThan(0));
"""
JAVA = """
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.assertTrue;
class ClockTest {
    @Test void expires() { assertTrue(java.time.LocalDate.now().getYear() < 2030); }
    @Test void control() { assertTrue(System.currentTimeMillis() > 0); }
}
"""
COMPILER = """
class Compile {
    public static void main(String[] args) {
        System.exit(javax.tools.ToolProvider.getSystemJavaCompiler().run(null,null,null,args));
    }
}
"""


def check(cwd, runner, command, options, zone="UTC", expected=1):
    p = subprocess.run(
        [
            sys.executable,
            "-m",
            "doomsdate",
            "check",
            "--adapter",
            runner,
            "--from",
            "2027-01-01",
            "--json",
            "-",
            *options,
            "--",
            *command,
        ],
        env=dict(os.environ, TZ=zone),
        cwd=cwd,
        text=True,
        capture_output=True,
        timeout=180,
        check=False,
    )
    if p.returncode != expected:
        raise RuntimeError(f"{runner} exited {p.returncode}: {p.stderr} {p.stdout[-1200:]}")
    data = json.loads(p.stdout)
    assert not data["reasons"] and not data["incomplete"]
    assert data["launches"] == 2 * len(data["plan"]) == 2 * data["coverage"]["verified"]
    print(runner, zone, data["verdict"], data["launches"], "runs", flush=True)
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dependencies", type=Path, help="directory containing node_modules and junit.jar")
    deps = parser.parse_args().dependencies.resolve()
    with tempfile.TemporaryDirectory() as folder:
        cwd = Path(folder)
        (cwd / "package.json").write_text('{"private":true}')
        (cwd / "node_modules").symlink_to(deps / "node_modules", target_is_directory=True)
        (cwd / "control.test.cjs").write_text(CONTROL)
        for zone in ("UTC", "America/New_York", "Europe/Paris"):
            check(
                cwd,
                "node",
                ["node", "--test", "control.test.cjs"],
                [
                    "--at",
                    "2028-02-29",
                    "--at",
                    "2028-03-12",
                    "--at",
                    "2028-03-26",
                    "--at",
                    "2028-10-29",
                    "--at",
                    "2028-11-05",
                ],
                zone,
                0,
            )
        for adapter, name, prefix in [
            ("jest", "expiry.test.js", ""),
            ("vitest", "expiry.test.mjs", "import {test, expect} from 'vitest';"),
        ]:
            (cwd / name).write_text(prefix + JS)
            result = check(cwd, adapter, [f"node_modules/.bin/{adapter}", name], ["--samples", "4"])
            assert any(
                f["date"].startswith("2030-12-31T23:59:00") and f["test"].endswith("expiry")
                for f in result["findings"]
            ), result["findings"]
        jar = str(deps / "junit.jar")
        (cwd / "Compile.java").write_text(COMPILER)
        (cwd / "ClockTest.java").write_text(JAVA)
        subprocess.run(["java", "Compile.java", "-cp", jar, "ClockTest.java"], cwd=cwd, check=True)
        result = check(
            cwd,
            "junit",
            ["java", "-jar", jar, "execute", "-cp", ".", "-c", "ClockTest"],
            ["--at", "2030-01-01"],
        )
        assert len(result["findings"]) == 1 and "expires" in result["findings"][0]["test"]


if __name__ == "__main__":
    main()
