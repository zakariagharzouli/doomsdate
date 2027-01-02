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
from .planner import make_plan
from .runner import Exhausted, when

SCHEMA = "doomsdate.samples/v1"


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:24]


def schedule(start, years, count, dates):
    return make_plan(start, years, count, dates)[0]


def sample(command, adapter, cwd, plan, budget, *, other_tree=None):
    # A relative virtualenv is shared infrastructure, unlike a project script.
    # Preserve the venv symlink when the reference has a different cwd.
    exe = Path(command[0])
    launch = command
    if adapter == "pytest" and not exe.is_absolute() and (exe.parent.parent / "pyvenv.cfg").is_file():
        launch = [str(exe.absolute()), *command[1:]]
    version = subprocess.check_output([launch[0], "--version"], cwd=cwd, timeout=10, text=True).strip()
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
    if adapter == "pytest":
        report["case_format"] = "pytest-nodeid/v1"
    rows = report["observations"]
    try:
        for at in plan:
            first, readings = observe(launch, adapter, cwd, at, budget, other_tree=other_tree)
            row = {
                "at": at,
                "date": when(at).isoformat(),
                "readings_ms": readings,
                "outcomes": first,
                "verified": False,
            }
            rows.append(row)
            again, readings = observe(launch, adapter, cwd, at, budget, other_tree=other_tree)
            row["readings_ms"] += readings
            row["outcomes"] = {
                k: first[k] if first.get(k) == again.get(k) else "unstable"
                for k in sorted(first.keys() | again.keys())
            }
            row["verified"] = True
    except (Exhausted, ValueError, OSError, ParseError) as exc:
        report["incomplete"] = f"{when(at).isoformat()}: {exc}"
    return report


def evaluate(current, base=None):
    """Missing coverage prevents a clean verdict. Known failures are not new."""
    reasons, findings, skipped = set(), [], []
    reports = [current] if base is None else [current, base]
    plan = current["plan"]
    fields = ("schema", "adapter", "runtime", "zone", "command", "plan")
    if (
        current["schema"] != SCHEMA
        or len(plan) < 2
        or plan != sorted(set(plan))
        or any(r[k] != current[k] for r in reports for k in fields)
        or any(r.get("case_format") != current.get("case_format") for r in reports)
    ):
        raise ValueError(
            "incompatible reports: check schema, test identities, command, runtime, zone and dates"
        )
    matrices = []
    for report in reports:
        planner = report.get("planner", {})
        if planner.get("omitted_hints") or planner.get("source_truncated"):
            reasons.add("source date candidates not fully sampled")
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
    failed = {"failed", "failed:collection", "failed:setup", "failed:teardown"}
    for test in sorted(names):
        if all(m.get(at, {}).get(test) == "skipped" for at in plan for m in matrices):
            skipped.append(test)
            continue
        origin = matrices[0].get(plan[0], {}).get(test)
        for at in plan:
            values = [m.get(at, {}).get(test) for m in matrices]
            for matrix, value in zip(matrices, values):
                if value in failed or value == "passed":
                    continue
                collection = test.partition("::")[0] + "::[collection]"
                if value is None and matrix.get(at, {}).get(collection) == "failed:collection":
                    continue  # attributed to the failed file, not each of its tests
                reasons.add(f"{test}: missing, skipped or unstable at {when(at).isoformat()}")
            if at == plan[0] and origin in failed:
                reasons.add(f"{test}: already failing at {when(at).isoformat()}")
            if values[0] not in failed or at == plan[0]:
                continue
            status = "unverified"
            if origin == "passed":
                if base is None:
                    status = "confirmed"
                elif values[1] == values[0]:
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
                    "phase": values[0].partition(":")[2] or "call",
                    "exact": False,
                }
            )
    blocked = any(f["status"] in ("new", "confirmed") for f in findings)
    return {
        "verdict": "regression" if blocked else "inconclusive" if reasons else "clean",
        "coverage": {
            "kind": "sampled",
            "planned": len(plan),
            "verified": len(matrices[0]),
            "continuous": False,
        },
        "range": {
            "start": when(plan[0]).isoformat(),
            "last_planned": when(plan[-1]).isoformat(),
            "last_verified": when(max(matrices[0])).isoformat() if matrices[0] else None,
            "horizon_end": current.get("planner", {}).get("horizon_end"),
        },
        "skipped": skipped,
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
        planner = {"method": "baseline", "hints": []}
    else:
        start = args.start or datetime.now().astimezone().replace(microsecond=0)
        plan, planner = make_plan(
            start, args.years, args.samples, args.at, cwd=Path.cwd(), command=command, adapter=args.adapter
        )
    if args.against:
        with checkout(args.against) as (cwd, sha):
            base = sample(command, args.adapter, cwd, plan, budget, other_tree=Path.cwd())
            base["revision"] = sha
    if base is not None and (base["schema"] != SCHEMA or base["plan"] != plan):
        raise ValueError("incompatible baseline schedule")
    report = sample(
        command, args.adapter, Path.cwd(), plan, budget, other_tree=Path.cwd() if args.against else None
    )
    if base is not None:
        report["reference"] = base.get("revision", "report")
    report["planner"] = planner
    report["launches"] = budget.used
    if args.against:
        report["reference_observations"] = base["observations"]
    report.update(evaluate(report, base))
    return report
