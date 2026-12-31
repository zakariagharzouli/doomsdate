"""Command line: ``ephemerides scan [options] -- pytest …``"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from . import __version__


def _date(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    p = argparse.ArgumentParser(prog="ephemerides", description="Compute when a program will change behaviour.")
    p.add_argument("--version", action="version", version=f"ephemerides {__version__}")
    sub = p.add_subparsers(dest="what", required=True)
    s = sub.add_parser("scan", help="find the dates at which a pytest suite will start to fail",
                       usage="ephemerides scan [options] [--] pytest [pytest options]",
                       description="Exit status: 0 nothing found, 1 a test will fail, 2 the scan could not run.")
    s.add_argument("--years", type=float, default=10, help="how far to look (default: 10)")
    s.add_argument("--from", type=_date, metavar="DATE", dest="start",
                   help="pretend the scan is made on that day (ISO format; default: now)")
    s.add_argument("--max-runs", type=int, default=40,
                   help="how far to dig: most observed runs of the whole suite, a run of a few tests "
                        "counting for its share (default: 40)")
    s.add_argument("--json", metavar="FILE", help="also write the report as JSON ('-': only that, on stdout)")
    s.add_argument("--quiet", "-q", action="store_true", help="no progress messages")
    s.add_argument("--keep", metavar="DIR", help="keep the logs and records of every run there")
    s.add_argument("command", nargs=argparse.REMAINDER, help="command that runs pytest")
    a = p.parse_args(argv)
    if not 0 < a.years <= 50:
        s.error("--years must be between 0 and 50")
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not command:
        s.error("give the command that runs your tests, e.g.: ephemerides scan -- pytest")

    from .scan import ScanError, scan
    from .shim import ShimError

    def say(text: str) -> None:
        if not a.quiet:
            print(f"… {text}", file=sys.stderr, flush=True)

    try:
        report = scan(command, years=a.years, max_runs=a.max_runs, say=say, keep=a.keep, start=a.start)
    except (ScanError, ShimError, FileNotFoundError) as e:
        print(f"ephemerides: {e}", file=sys.stderr)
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
    return 1 if report.will_fail else 0
