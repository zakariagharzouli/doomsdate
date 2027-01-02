"""Command line: ``doomsdate scan [options] -- pytest …``"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import __version__
from .runner import Budget


def _date(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone()


CREDIT = f"Scanned with doomsdate {__version__}, a free tool by Residual Labs · https://residual-labs.fr/en/doomsdate"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    p = argparse.ArgumentParser(
        prog="doomsdate", description="Compute when a program will change behaviour.", epilog=CREDIT
    )
    p.add_argument("--version", action="version", version=f"doomsdate {__version__}")
    sub = p.add_subparsers(dest="what", required=True)
    s = sub.add_parser(
        "scan",
        epilog=CREDIT,
        help="find the dates at which a pytest suite will start to fail",
        usage="doomsdate scan [options] [--] pytest [pytest options]",
        description="Exit status: 0 nothing found, 1 a test will fail, 2 the scan could not run, 3 budget exhausted.",
    )
    check = sub.add_parser("check", help="compare repeated calendar samples", epilog=CREDIT)
    check.add_argument("--adapter", choices=["node", "pytest", "jest", "vitest", "junit"], default="pytest")
    check.add_argument("--at", type=_date, action="append", help="explicit future instant, repeatable")
    check.add_argument("--samples", type=int, default=12, help="sample count including the starting instant")
    ref = check.add_mutually_exclusive_group()
    ref.add_argument("--against", help="trusted local Git revision to run in a temporary worktree")
    ref.add_argument("--baseline", help="previous check JSON for the same plan")
    diff = sub.add_parser("diff", help="compare two saved check reports", epilog=CREDIT)
    diff.add_argument("base")
    diff.add_argument("candidate")
    diff.add_argument("--json", metavar="FILE")
    s.add_argument("--max-runs", type=int, default=40, help="weighted exploration budget")
    s.add_argument("--keep", metavar="DIR", help="keep the logs and records of every run there")
    for parser in (s, check, diff):
        parser.add_argument(
            "--no-credit",
            action="store_true",
            help="leave out the last line of the report, which names the tool and its authors",
        )
    for parser in (s, check):
        parser.add_argument("--years", type=float, default=10)
        parser.add_argument("--from", type=_date, metavar="DATE", dest="start")
        parser.add_argument("--budget-seconds", type=float, help="wall time for test launches")
        parser.add_argument("--max-launches", type=int, help="total test runner launches, including retries")
        parser.add_argument("--json", metavar="FILE", help="write JSON ('-' for stdout only)")
        parser.add_argument("--quiet", "-q", action="store_true")
        parser.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    if a.what == "diff":
        return _check(a, [], Budget())
    if (
        a.budget_seconds is not None
        and (not math.isfinite(a.budget_seconds) or a.budget_seconds <= 0)
        or a.max_launches is not None
        and a.max_launches <= 0
    ):
        p.error("budgets must be positive and finite")
    budget = Budget(a.budget_seconds, a.max_launches)
    if not 0 < a.years <= 50:
        s.error("--years must be between 0 and 50")
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    if a.what == "check":
        if a.samples < 2:
            check.error("at least two samples required")
        defaults = {
            "node": ["node", "--test"],
            "pytest": [sys.executable, "-m", "pytest"],
            "jest": ["node_modules/.bin/jest"],
            "vitest": ["node_modules/.bin/vitest", "run"],
        }
        if a.adapter == "junit" and not command:
            check.error("supply java -jar junit-platform-console-standalone.jar execute ...")
        return _check(a, command or defaults[a.adapter], budget)
    if not command:
        s.error("give the command that runs your tests, e.g.: doomsdate scan -- pytest")

    from .scan import ScanError, scan
    from .shim import ShimError

    def say(text: str) -> None:
        if not a.quiet:
            print(f"… {text}", file=sys.stderr, flush=True)

    try:
        report = scan(
            command, years=a.years, max_runs=a.max_runs, say=say, keep=a.keep, start=a.start, budget=budget
        )
    except (ScanError, ShimError, FileNotFoundError) as e:
        print(f"doomsdate: {e}", file=sys.stderr)
        return 2
    if a.json:
        text = json.dumps(report.as_json(), indent=1, ensure_ascii=False)
        if a.json == "-":
            print(text)
        else:
            with open(a.json, "w", encoding="utf-8") as f:
                f.write(text + "\n")
    if a.json != "-":
        print(report)
        if not a.no_credit:
            print(f"\n{CREDIT}")
    return 3 if report.scanner.incomplete else 1 if report.will_fail else 0


def _check(args, command, budget):
    from .gate import check, evaluate
    from .shim import ShimError

    try:
        if args.what == "diff":
            result = evaluate(
                json.loads(Path(args.candidate).read_text()), json.loads(Path(args.base).read_text())
            )
        else:
            result = check(args, command, budget)
        if args.json:
            text = json.dumps(result, indent=2) + "\n"
            if args.json == "-":
                print(text, end="")
            else:
                Path(args.json).write_text(text)
    except (
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        OSError,
        subprocess.SubprocessError,
        ShimError,
    ) as exc:
        print(f"doomsdate: {exc}", file=sys.stderr)
        return 2
    if args.json != "-":
        coverage = result["coverage"]
        print(
            f"Sampled check: {result['verdict']} ({coverage['verified']}/{coverage['planned']} dates verified)"
        )
        span = result["range"]
        print(f"Planned samples from {span['start']} through {span['last_planned']}.")
        if span["horizon_end"]:
            print(f"Requested horizon ends at {span['horizon_end']}.")
        print(
            f"Last verified sample: {span['last_verified'] or 'none'}. Dates between samples remain unverified."
        )
        if result["skipped"]:
            print(f"Skipped at every sample: {len(result['skipped'])} (including expected failures)")
        for finding in result["findings"]:
            print(f"{finding['status']:12} {finding['date']}  {finding['test']} ({finding['phase']})")
        for reason in result["reasons"]:
            print(f"Uncertain: {reason}")
        if not args.no_credit:
            print(f"\n{CREDIT}")
    return {"clean": 0, "regression": 1, "inconclusive": 3}[result["verdict"]]
