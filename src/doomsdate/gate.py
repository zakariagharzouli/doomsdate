"""Reproducible sampled checks. Compare only observations at identical instants."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from xml.etree.ElementTree import ParseError

from .adapters import observe
from .runner import DAY, SECOND, Exhausted, calendar_points, when

SCHEMA = "doomsdate.samples/v1"


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:24]


def schedule(start, years, count, dates):
    lo = int(start.timestamp() * SECOND)
    hi = lo + int(years * 365.2425 * DAY)
    if dates:
        points = [int(x.timestamp() * SECOND) for x in dates]
        if any(not lo < x < hi for x in points):
            raise ValueError("each --at must be inside the horizon and after --from")
    else:
        points = calendar_points(lo, hi)[: count - 1]
    if not points:
        raise ValueError("no future samples in this horizon")
    return sorted({lo, *points})


def sample(command, adapter, cwd, plan, budget):
    version = subprocess.check_output([command[0], "--version"], cwd=cwd, timeout=10, text=True).strip()
    report = {
        "schema": SCHEMA,
        "adapter": adapter,
        "runtime": version,
        "zone": os.environ.get("TZ") or str(time.tzname),
        "command": command,
        "plan": plan,
        "observations": [],
        "incomplete": None,
    }
    rows = report["observations"]
    try:
        for at in plan:
            first, readings = observe(command, adapter, cwd, at, budget)
            row = {
                "at": at,
                "date": when(at).isoformat(),
                "readings_ms": readings,
                "outcomes": first,
                "verified": False,
            }
            rows.append(row)
            again, readings = observe(command, adapter, cwd, at, budget)
            row["readings_ms"] += readings
            row["outcomes"] = {
                k: first[k] if first.get(k) == again.get(k) else "unstable"
                for k in sorted(first.keys() | again.keys())
            }
            row["verified"] = True
    except (Exhausted, ValueError, OSError, ParseError) as exc:
        report["incomplete"] = str(exc)
    return report


def evaluate(current, base=None):
    """Missing coverage prevents a clean verdict. Known failures are not new."""
    reasons, findings = set(), []
    reports = [current] if base is None else [current, base]
    plan = current["plan"]
    fields = ("schema", "adapter", "runtime", "zone", "command", "plan")
    if (
        current["schema"] != SCHEMA
        or len(plan) < 2
        or plan != sorted(set(plan))
        or any(r[k] != current[k] for r in reports for k in fields)
    ):
        raise ValueError("incompatible reports: check schema, command, runtime, zone and dates")
    matrices = []
    for report in reports:
        rows = report["observations"]
        if [r["at"] for r in rows] != plan[: len(rows)]:
            raise ValueError("invalid observation order or duplicate instant")
        if report["incomplete"] or len(rows) != len(plan):
            reasons.add(report["incomplete"] or "incomplete schedule")
        matrix = {}
        for row in rows:
            if row["verified"] is True and len(row["readings_ms"]) >= 2 and row["outcomes"]:
                matrix[row["at"]] = row["outcomes"]
            else:
                reasons.add("unverified observation")
        matrices.append(matrix)
    names = {name for matrix in matrices for cases in matrix.values() for name in cases}
    if not names:
        reasons.add("no comparable tests")
    for test in sorted(names):
        origin = matrices[0].get(plan[0], {}).get(test)
        for at in plan:
            values = [m.get(at, {}).get(test) for m in matrices]
            if any(v not in ("passed", "failed") for v in values):
                reasons.add(f"{test}: missing, skipped or unstable")
            if at == plan[0] and origin == "failed":
                reasons.add(f"{test}: already failing at start")
            if values[0] != "failed" or at == plan[0]:
                continue
            status = "unverified"
            if origin == "passed":
                if base is None:
                    status = "confirmed"
                elif values[1] == "failed":
                    status = "known"
                elif values[1] == "passed" and matrices[1].get(plan[0], {}).get(test) == "passed":
                    status = "new"
            if status == "unverified":
                reasons.add(f"{test}: no comparable baseline")
            findings.append(
                {
                    "test": test,
                    "id": fingerprint(current["adapter"], test, at),
                    "at": at,
                    "date": when(at).isoformat(),
                    "status": status,
                    "exact": False,
                }
            )
    blocked = any(f["status"] in ("new", "confirmed") for f in findings)
    return {
        "verdict": "regression" if blocked else "inconclusive" if reasons else "clean",
        "reasons": sorted(reasons),
        "findings": findings,
    }


@contextmanager
def checkout(ref: str):
    """Run a trusted revision in a detached worktree, preserving the user's tree."""

    def git(*args):
        return subprocess.check_output(["git", *args], text=True, stderr=subprocess.PIPE).strip()

    sha = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
    prefix = git("rev-parse", "--show-prefix")
    with tempfile.TemporaryDirectory() as tmp:
        root = str(Path(tmp) / "base")
        git("worktree", "add", "--detach", "--quiet", root, sha)
        try:
            yield Path(root) / prefix, sha
        finally:
            git("worktree", "remove", "--force", root)


def check(args, command, budget):
    base = None
    if args.baseline:
        base = json.loads(Path(args.baseline).read_text())
    if base is not None and not args.start and not args.at:
        plan = base["plan"]
    else:
        start = args.start or datetime.now().astimezone().replace(microsecond=0)
        plan = schedule(start, args.years, args.samples, args.at)
    if args.against:
        with checkout(args.against) as (cwd, sha):
            base = sample(command, args.adapter, cwd, plan, budget)
            base["revision"] = sha
    if base is not None and (base["schema"] != SCHEMA or base["plan"] != plan):
        raise ValueError("incompatible baseline schedule")
    report = sample(command, args.adapter, Path.cwd(), plan, budget)
    if base is not None:
        report["reference"] = base.get("revision", "report")
    report["launches"] = budget.used
    if args.against:
        report["reference_observations"] = base["observations"]
    report.update(evaluate(report, base))
    return report
