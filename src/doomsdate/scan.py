"""Find when a test suite will change its mind, and why.

    observe   run the suite once, following the clock: each test yields the set
              of launch instants for which it would unfold identically
    explore   re-run, elsewhere in time, only the tests and only the instants
              that this knowledge does not cover
    refine    close in on the exact instant where a test starts to fail
    confirm   run the failing tests just before and just after, untouched, under
              a shifted system clock
    straddle  start tests so that midnight, or any other instant that matters,
              falls between two of their clock readings

Exploration is driven by the program's own conditions ("this branch would flip
on 1 June 2031"), not by a list of dates to try.
"""

from __future__ import annotations

import bisect
import hashlib
import itertools
import json
import math
import os
import pickle
import re
import shlex
import shutil
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Iterator

from . import shim
from .runner import Budget, Exhausted, calendar_points
from .spans import Spans

SECOND = 1_000_000
MINUTE, HOUR, DAY = 60 * SECOND, 3600 * SECOND, 86400 * SECOND
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
AFTER = 2 * SECOND          # how far behind a boundary a probe is launched
EXACT = 5 * SECOND          # two pieces this close leave no doubt in between
GOOD = {"passed", "xfailed", "skipped", "xpassed"}


def when(us: int) -> datetime:
    return (EPOCH + timedelta(microseconds=us)).astimezone()


class ScanError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# What is known about one test
# --------------------------------------------------------------------------


@dataclass
class Seen:
    """One traced execution of a test."""

    at: int                      # start of the test
    outcome: str
    error: str
    region: Spans                # starts reproducing this execution
    guards: list[dict]
    sets: list[Spans]
    guarded: bool = True
    goals: dict[int, Spans] | None = None  # see Scanner._goals

    def truth(self, g: dict) -> tuple[Spans, int]:
        """Solution of a guard, and what to add to it to get test starts."""
        return self.sets[g["truth"]], self.at - g["origin"]

    def piece(self, g: dict, at: int) -> tuple[int, int] | None:
        sp, d = self.truth(g)
        p = sp.at(at - d)
        return (p[0] + d, p[1] + d) if p else None


@dataclass
class Test:
    name: str
    outcome: str                 # today, uninstrumented
    offset: int = 0              # longest delay seen between launch and test
    duration: int = 0
    seen: list[Seen] = field(default_factory=list)
    covered: Spans = field(default_factory=Spans)
    opaque: dict[str, str] = field(default_factory=dict)   # why nothing can be proved
    conflicts: int = 0
    known: dict[tuple, set] = field(default_factory=lambda: defaultdict(set))
    tried: dict[tuple, int] = field(default_factory=lambda: defaultdict(int))
    moods: set = field(default_factory=set)
    launches: list[int] = field(default_factory=list)      # instants tried while exploring
    widths: list[int] = field(default_factory=list)        # of the doubtful stretch, while refining
    sooner: int = 0              # tries before the first known failure
    solved: bool = False         # at least one run has all its conditions solved
    torn: list[dict] = field(default_factory=list)  # conditions that an instant passing during the test would change
    crossed: bool = False  # … and it was tried
    lured: bool = False          # its conditions follow the launch instead of telling when things change

    @property
    def span(self) -> int:
        """Room needed after a launch for this test to start and finish."""
        return self.offset + self.duration + 3 * SECOND

    def pieces(self) -> list[tuple[int, int, Seen]]:
        """Known stretches of time, in order, with the run that explains each."""
        out: list[tuple[int, int, Seen]] = []
        for s in self.seen:
            if self.conflicts:
                out.append((s.at, s.at + 1, s))
            else:
                out += [(a, b, s) for a, b in s.region]
        out.sort(key=lambda p: p[0])
        return out


def _where(frames: Iterable) -> tuple[str, int, str]:
    """The program's own line, rather than the library line it called."""
    frames = list(frames)
    for f in frames:
        if not any(part in f[0] for part in ("/lib/python", "site-packages", "<frozen", "<string>")):
            return tuple(f)  # type: ignore[return-value]
    return tuple(frames[0]) if frames else ("?", 0, "?")  # type: ignore[return-value]


def _tail(log: str) -> str:
    with open(log, encoding="utf-8", errors="replace") as f:
        return f.read()[-3000:]


def _belongs(test: str, node: str) -> bool:
    """Whether a test is inside what pytest could not collect: a class, a file, a package, everything."""
    node = node.removesuffix("/__init__.py")
    return node in ("", ".", test) or test.startswith((node + "::", node + "/"))


def _brief(text: str, node: str) -> str:
    """The place and the message, out of the traceback of a file that cannot be loaded."""
    place, message = "", ""
    for line in text.splitlines():
        if m := re.match(r"(\S+:\d+): in ", line):
            place, message = m[1] + ": ", ""
        elif line.startswith("E  ") and not message:
            message = line[1:].strip()
    if not message:
        lines = [x.strip("!= ") for x in text.splitlines()
                 if x.strip("!= .") and not re.search(r"(ran|passed|failed|errors?|warnings?) in [\d.]+s", x)]
        message = lines[-1] if lines else "no message"
    return ("cannot be loaded: " if node or place else "the run stopped before the end of this test: ") + (place + message)[:550]


def _key(g: dict) -> tuple:
    f = g["frames"][0] if g["frames"] else ("?", 0, "?")
    return (f[0], f[1], g["op"], re.sub(r"\d+", "", g["expr"]))  # one line may hold several conditions


# --------------------------------------------------------------------------
# Scanner
# --------------------------------------------------------------------------


@dataclass
class Torn:
    """A test that fails when some instant passes while it runs, or since its file was loaded."""

    test: str
    at: int                      # such an instant, at which it was seen to fail
    every: int                   # mean time between two of them
    width: int                   # between the two readings of the clock, when observed
    loading: bool                # the first one was made before the test
    condition: str
    file: str
    line: int
    error: str

    def as_json(self) -> dict:
        return {"test": self.test, "seen_at": when(self.at).isoformat(), "mean_period_seconds": self.every // SECOND,
                "width_seconds": round(self.width / SECOND, 6), "since_loading": self.loading,
                "condition": self.condition, "file": self.file, "line": self.line, "error": self.error}


@dataclass
class Change:
    """A test whose outcome changes at a computed instant."""

    test: str
    at: int                      # first instant (clock reading) of the new outcome
    until: int | None            # end of that stretch, or a later date with the former outcome
    before: str
    after: str
    exact: bool                  # both sides are known up to the very instant
    condition: str = ""
    file: str = ""
    line: int = 0
    function: str = ""
    error: str = ""
    confirmed: bool | None = None
    failing_share: float = 0.0   # of the horizon known to be failing
    stretches: int = 1
    all_known: bool = False      # the whole horizon is accounted for
    start: int = 0               # first test start known to give the new outcome
    last: int = 0                # end of the starts known to give the former one
    until_known: bool = False    # nothing else was seen, nor computed, up to ``until``
    chance: bool = False         # until then, the test passes or fails by chance

    def as_json(self) -> dict:
        return {
            "test": self.test, "from": when(self.at).isoformat(),
            "test_id": hashlib.sha256(self.test.encode()).hexdigest()[:24],
            "between": [when(self.last).isoformat(), when(self.start).isoformat()],
            "until": when(self.until).isoformat() if self.until and self.until_known else None,
            "over_by": when(self.until).isoformat() if self.until else None,
            "before": self.before, "after": self.after, "exact": self.exact,
            "resolution_us": max(0, self.start - self.last),
            "boundary_proven": self.exact and self.start == self.last,
            "status": {True: "confirmed", False: "contradicted", None: "unverified"}[self.confirmed],
            "confirmed": self.confirmed, "condition": self.condition, "file": self.file,
            "line": self.line, "function": self.function, "error": self.error,
            "failing_share": round(self.failing_share, 6), "stretches": self.stretches, "all_known": self.all_known,
            "by_chance_before": self.chance,
        }


class Scanner:
    def __init__(self, command: list[str], *, years: float = 10, max_runs: int = 40,
                 cwd: str | None = None, say: Callable[[str], None] = lambda s: None,
                 timeout: float | None = None, keep: str | None = None, start: datetime | None = None,
                 budget: Budget | None = None):
        self.budget = budget or Budget()
        self.incomplete = None
        self.command, self.cwd, self.say = command, cwd, say
        self.max_runs, self.timeout = max_runs, timeout
        self.start_ns = time.time_ns()
        self.origin = None if start is None else int(start.timestamp()) * SECOND
        self.lo = self.start_ns // 1000 if self.origin is None else self.origin
        self.hi = self.lo + int(years * 365.2425 * DAY)
        self.lib = shim.build()
        self.dir = keep or tempfile.mkdtemp(prefix="doomsdate-")
        self.keep = keep is not None
        os.makedirs(self.dir, exist_ok=True)
        self.tests: dict[str, Test] = {}
        self.today: dict[str, str] = {}
        self.unfollowed: dict[str, str] = {}
        self.aside: dict[str, Test] = {}
        self.unstable: set[str] = set()
        self.torn: list[Torn] = []
        self.lengths: dict[str, int] = {}  # of the tests, untouched
        self.dice: dict[str, set] = defaultdict(set)  # where random numbers stood after the tests that drew some
        self.files: list[str] = []
        self.swept = 0
        self.trials: dict[str, dict[int, dict]] = defaultdict(dict)  # untouched runs at other dates
        self.company: dict[str, set[str]] = {}  # tests that fail today without others, and those to run with them
        self.alone: dict[str, list[set[str]]] = defaultdict(list)  # selections with which a test passes today
        self.swayings = 0
        self.runs = {"observe": 0, "plain": 0}
        self.effort = 0.0  # observed runs, those of a few tests counting for their share
        self.pondered = 0.0  # seconds spent choosing where to start
        self.whole = 0.0   # seconds of an observed run of all tests
        self.seconds = 0.0
        self.base_seconds = 0.0
        self.log: list[dict] = []
        self._path = os.path.join(self.dir, "path")
        os.makedirs(self._path, exist_ok=True)
        link = os.path.join(self._path, "doomsdate")
        if not os.path.lexists(link):
            os.symlink(os.path.dirname(os.path.abspath(__file__)), link)

    # -- running -----------------------------------------------------------------

    def run(self, mode: str, launch: int | None = None, only: Iterable[str] | None = None,
            aim: dict[str, tuple] | None = None) -> dict:
        """One execution of all tests, or of those asked for and whatever they rely on.

        ``aim``: instants that must pass during these tests (see ``shim.Turn``).
        """
        if only is None:
            return self._run(mode, launch, None)
        only = set(only)
        ran = only.union(*(self.company.get(n, ()) for n in only))
        data = self._run(mode, launch, ran, aim)
        data["tests"] = {n: t for n, t in data["tests"].items() if n in only}
        if mode == "plain":
            lean = self._leaning(data, ran)
            if lean:
                data["tests"].update(self.run(mode, launch, lean, aim)["tests"])
        return data

    def _leaning(self, data: dict, ran: set[str]) -> set[str]:
        """Tests whose failure only says that the tests they rely on were left out.

        Running a few tests instead of all of them is worth a lot of time, but some
        only pass after others.  Before a failure is put down to the date, the same
        selection, or a smaller one, must have passed today.
        """
        bad = {n for n, t in data["tests"].items() if t["outcome"] not in GOOD and self.today.get(n) in GOOD
               and n not in self.company and not any(s <= ran for s in self.alone[n])}
        if not bad:
            return set()
        now = self._run("plain", None, bad)["tests"]
        lean = {n for n in bad if n not in now or now[n]["outcome"] not in GOOD}
        for n in bad - lean:
            self.alone[n].append(bad)
        if not lean:
            return lean
        self._accompany(lean, None, True)
        return lean

    def _swayed(self, names: set[str], x: int) -> set[str]:
        """The converse: tests that pass with few others on a date when all tests together make them fail."""
        names = {n for n in names if n not in self.company}
        if not names or len(names) == len(self.today) or self.swayings > 3:
            return set()
        self.swayings += 1
        for _ in range(3):  # a test that fails by chance would hardly alternate so well
            for only, good in ((None, False), (names, True)):
                got = self._run("plain", x, only)["tests"]
                names = {n for n in names if n in got and (got[n]["outcome"] in GOOD) is good}
                if not names:
                    return names
        self._accompany(names, x, False)
        return names

    def _accompany(self, names: set[str], x: int | None, good: bool) -> None:
        """From now on, run these tests with the others of their file, if that is enough, or with all."""
        files = {n.partition("::")[0] for n in names}
        near = {n for n in self.today if n.partition("::")[0] in files}
        got = self._run("plain", x, near)["tests"]
        for n in names:
            enough = n in got and (got[n]["outcome"] in GOOD) is good
            file = n.partition("::")[0]
            self.company[n] = {m for m in near if m.partition("::")[0] == file} if enough else set(self.today)
            if n in self.tests:  # what those others did with the clock was not put down to this one
                test = self.tests[n]
                test.opaque["others"] = "relies on the tests before it"
                test.covered, test.conflicts = Spans(), 0
                for s in test.seen:
                    s.region = Spans([(s.at, s.at + 1)])
                    test.covered = test.covered | s.region

    def _run(self, mode: str, launch: int | None, only: Iterable[str] | None,
             aim: dict[str, tuple] | None = None) -> dict:
        """One execution of the user's command, its clock starting at ``launch``."""
        n = sum(self.runs.values())
        out = os.path.join(self.dir, f"{n:03d}.pickle")
        only = None if only is None else sorted(only)
        orders = {"mode": mode, "out": out, "only": only, "files": self.files, "aim": aim,
                  "lengths": self.lengths if mode == "observe" else {}, "patience": 60 + 10 * self.base_seconds,
                  # Observation regions are shifted from process to test start.
                  # Solve beyond the edges, then clip to the requested horizon.
                  "lo": self.lo - HOUR, "hi": self.hi + HOUR}
        path = os.path.join(self.dir, f"{n:03d}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(orders, f)
        env = dict(os.environ)
        begin = time.monotonic()
        launch = self.origin if launch is None else launch
        shift = 0 if launch is None else launch - time.time_ns() // 1000
        env = shim.environment(env, shift, self.start_ns, self.lib)
        env["DOOMSDATE_SCAN"] = path
        old = env.get("PYTEST_ADDOPTS")
        if old is not None:
            env["DOOMSDATE_PYTEST_ADDOPTS"] = old
        env["PYTEST_ADDOPTS"] = " ".join([old or "", "-p doomsdate.plugin --maxfail=0",
                                          "--continue-on-collection-errors -o",
                                          shlex.quote("cache_dir=" + os.path.join(self.dir, "cache"))])
        env["PYTHONPATH"] = os.pathsep.join(p for p in (self._path, env.get("PYTHONPATH")) if p)
        log = os.path.join(self.dir, f"{n:03d}.log")
        limit = self.timeout or (max(120.0, 15 * self.base_seconds) if self.base_seconds else 3600.0)
        with open(log, "wb") as f:
            killed = self.budget.execute(self.command, self.cwd, env, f, limit) is None
        self.runs[mode] += 1
        took = time.monotonic() - begin
        self.seconds += took
        self.log.append({"mode": mode, "launch": launch, "tests": None if only is None else len(only),
                         "seconds": round(took, 2)})
        if not os.path.exists(out):
            if n == 0 or n == 1 and not killed:
                raise ScanError(f"the command did not run pytest to completion ({mode} run):\n{_tail(log)}")
            data = {"launch": launch, "tests": {}, "errors": [], "exit": -1}  # killed
        else:
            with open(out, "rb") as f:
                data = pickle.load(f)
            if launch is not None and not -100_000 <= data["launch"] - launch <= took * SECOND + 100_000:
                raise ScanError("pytest clock verification failed")
            if not self.keep:
                os.unlink(out)
        if data["exit"] not in (0, 1, 5) and not any(t.get("stopped") for t in data["tests"].values()):
            data["errors"].append(("", _tail(log)))  # pytest itself gave up
        for name, t in data["tests"].items():
            if "dice" in t and t["outcome"] in GOOD:
                self.dice[name].add(tuple(t["dice"]))
                if name in self.tests:
                    self._roll(self.tests[name])
        self._never_started(data, self.today if only is None else only)
        return data

    @staticmethod
    def _never_started(data: dict, names: Iterable[str]) -> None:
        """A test whose file cannot be loaded any more fails, although it never ran."""
        if not data["errors"]:
            return
        for name in names:
            for node, text in data["errors"]:
                if name not in data["tests"] and _belongs(name, node):
                    data["tests"][name] = {
                        "start": data["launch"], "duration": 0, "outcome": "failed", "error": _brief(text, node),
                        "region": data.get("import_region"), "guards": [], "leaks": [],
                        "native": 0, "spawned": 0, "incomplete": data.get("import_incomplete")}

    def observe(self, launch: int | None, only: Iterable[str] | None) -> dict[str, Seen]:
        data = self.run("observe", launch, only)
        took = self.log[-1]["seconds"]
        self.whole = self.whole or took
        self.effort += min(1.0, max(0.25, took / self.whole)) if self.whole else 1.0
        if data["exit"] < 0:  # too slow, or killed: perhaps because of us
            data = {**self.run("plain", launch, only), "sets": [], "imports": []}
            for t in data["tests"].values():
                t.update(region=Spans([(t["start"], t["start"] + 1)]).pack(), guards=[], leaks=[], native=0,
                         spawned=0, incomplete="cannot be observed at every date")
        self._give_up({n: t["slow"] for n, t in data["tests"].items() if t.get("slow")}, data, launch)
        lean: set[str] = set()
        if only is not None:
            only = set(only)
            lean = self._leaning(data, only)
            only -= lean
        sets = [Spans.unpack(b) for b in data["sets"]]
        out: dict[str, Seen] = {}
        for name, t in data["tests"].items():
            if name in lean or name in self.today and self.today[name] not in GOOD:
                continue
            test = self.tests.get(name)
            if test is None:
                if only is not None:
                    continue
                test = self.tests[name] = Test(name, self.today.get(name, t["outcome"]))
            region = Spans.unpack(t["region"]) & Spans([(self.lo, self.hi)])
            if name in self.company:
                region, test.opaque["others"] = Spans([(t["start"], t["start"] + 1)]), "relies on the tests before it"
            seen = Seen(t["start"], t["outcome"], t["error"], region, t["guards"] + data["imports"], sets)
            out[name] = seen
            self._learn(test, seen, t, data)
        for name in only or ():
            if name not in out and name in self.tests:
                self.unfollowed[name] = f"did not run on {when(data['launch']):%Y-%m-%d %H:%M:%S}"
                del self.tests[name]
        if lean:
            out.update(self.observe(launch, lean))
        return out

    def _give_up(self, slow: dict[str, str], data: dict, launch: int | None) -> None:
        """Tests interrupted because following them took too long have no outcome: run them as they are."""
        known = {n for n in slow if n in self.tests}
        got = self.run("plain", launch, known)["tests"] if known else {}
        for n, why in slow.items():
            t = data["tests"].pop(n)
            if n in got:
                data["tests"][n] = {**t, **got[n], "region": Spans([(got[n]["start"], got[n]["start"] + 1)]).pack(),
                                    "guards": [], "leaks": [], "torn": [], "incomplete": ""}
                self.tests[n].opaque["slow"] = "at some dates, " + why.partition(": ")[2]
            elif n not in known:
                self.unfollowed[n] = why

    def _learn(self, test: Test, seen: Seen, t: dict, data: dict) -> None:
        test.offset = max(test.offset, t["start"] - data["launch"])
        test.duration = max(test.duration, t["duration"])
        test.torn += t.get("torn") or []
        if t["leaks"]:
            k = t["leaks"][0]
            f = _where(k["frames"])
            test.opaque["leak"] = f"{k['what']} at {os.path.basename(f[0])}:{f[1]}"
        if t["native"] > 0:
            test.opaque["native"] = f"{t['native']} clock readings by native code"
        loaded = data.get("loaded") or {}
        for file in ("", test.name.partition("::")[0]):
            if file in loaded:
                test.opaque["import"] = loaded[file]
        self._roll(test)
        if t["spawned"]:
            test.opaque["process"] = f"{t['spawned']} processes started"
        self._add(test, seen)
        if t["incomplete"] and not test.solved:
            test.opaque["incomplete"] = t["incomplete"]
        elif not t["incomplete"]:  # an unfinished run promises nothing, but the others stand
            test.solved = True
            test.opaque.pop("incomplete", None)
        for g in seen.guards:
            test.known[_key(g)].add(g["outcome"])

    def _leave(self, name: str) -> None:
        """Put aside a test that cannot be followed, or passes and fails at a same date."""
        if name in self.tests:
            self.aside[name] = self.tests.pop(name)

    def _roll(self, test: Test) -> None:
        if len(self.dice[test.name]) > 1:
            test.opaque["dice"] = "depends on values drawn at random"

    @staticmethod
    def _add(test: Test, seen: Seen) -> None:
        for old in test.seen:
            if old.outcome != seen.outcome and (old.region.at(seen.at) or seen.region.at(old.at)):
                test.conflicts += 1  # something else than the followed clock matters
        test.seen.append(seen)
        test.covered = test.covered | seen.region

    # -- step 1: today -------------------------------------------------------------

    def baseline(self) -> None:
        self.say("running the suite as it is …")
        plain = self.run("plain")
        self.base_seconds = self.seconds
        self.today = {n: t["outcome"] for n, t in plain["tests"].items()}
        self.lengths = {n: t["duration"] for n, t in plain["tests"].items()}
        self.files = sorted({n.partition("::")[0] for n in self.today})
        if not self.today:
            raise ScanError("no test was run" + "".join(f"\n{n}: {e[-1500:]}" for n, e in plain["errors"][:3]))
        failing = sum(o not in GOOD for o in self.today.values())
        self.say(f"{len(self.today)} tests, {failing} already failing "
                 f"({self.base_seconds:.1f} s); observing them …")
        first = self.observe(None, None)
        differ = [n for n in first if first[n].outcome != self.today[n]]
        differ += [n for n in self.today if self.today[n] in GOOD and n not in first]
        if differ:  # flaky, or disturbed by the instrumentation?
            again = self.run("plain", None, differ)["tests"]
            for n in differ:
                if n in again and again[n]["outcome"] == self.today[n]:
                    self.unfollowed[n] = first[n].error if n in first else self.unfollowed.get(n, "did not run")
                else:
                    self.unstable.add(n)
                self._leave(n)

    # -- step 2: explore -----------------------------------------------------------

    @property
    def active(self) -> list[Test]:
        """Tests about which something remains to be learnt."""
        return [t for t in self.tests.values() if t.opaque or t.covered.measure() < self.hi - self.lo - HOUR]

    def _moods(self) -> list[tuple[str, int]]:
        """Calendar situations worth trying on code that cannot be followed."""
        now = when(self.lo)
        out: list[tuple[str, int]] = []

        def add(name: str, *ymd: int) -> None:
            try:
                t = datetime(*ymd).astimezone()  # type: ignore[arg-type]
            except (ValueError, OverflowError):
                return
            us = int(t.timestamp()) * SECOND
            if self.lo + MINUTE < us < self.hi - HOUR:
                out.append((name, us))

        y = now.year
        last = when(self.hi).year
        add("new year", y + 1, 1, 1, 0, 30)
        for leap in range(y, y + 9):
            if leap % 4 == 0 and (leap % 100 or leap % 400 == 0):
                add("29 february", leap, 2, 29, 12)
                add("year after leap", leap + 1, 2, 28, 23)
                break
        add("end of year", y + 1, 12, 31, 23)
        add("31st", y + 1, 5, 31, 9)
        add("sunday evening", y + 1, 6, 6, 22)
        add("after 2038", 2038, 1, 20, 12)
        add("mid-term", (y + last) // 2, 7, 14, 15)
        add("far", last, now.month, min(now.day, 28), 6)
        base = shim_tz_changes(self.lo, self.hi)
        out += [("clock change", t) for t in base[:2]]
        out.append(("horizon", self.hi - DAY))
        return out

    def _goals(self, t: Test, s: Seen) -> dict[int, Spans]:
        """For the conditions that have only gone one way, by rank: where to start to see the other one.

        Those evaluated before must answer the same, or the condition may not
        even be reached: "it is a Friday", "it is the 13th", "it is June".
        """
        if s.goals is None:
            s.goals, begin = {}, time.monotonic()
            way: Spans | None = Spans([(self.lo, self.hi)])
            for i, g in enumerate(s.guards):
                sp, d = s.truth(g)
                if way is not None and self.pondered + time.monotonic() - begin > 10 + 0.1 * self.seconds:
                    way = None  # too long for this suite: each condition by itself
                if g["op"] == "pin" or len(t.known[_key(g)]) < 2:
                    away = sp.complement(self.lo - d, self.hi - d).shift(d)
                    s.goals[i] = Spans((away if way is None else way & away).pairs[:400])
                if way is not None:
                    way = way & sp.shift(d)
            self.pondered += time.monotonic() - begin
        return s.goals

    def _targets(self, t: Test) -> list[tuple[float, tuple, Spans]]:
        """Conditions of a test that have only ever gone one way."""
        out = []
        done = set()
        for s in t.seen:
            for i, away in self._goals(t, s).items():
                g = s.guards[i]
                k = _key(g)
                if g["op"] == "pin":
                    if len(t.known[k]) > 2:
                        continue
                    weight = 1.5
                elif len(t.known[k]) > 1:
                    continue
                else:
                    weight = 8.0
                if (k, g["truth"], s.at) in done:
                    continue
                done.add((k, g["truth"], s.at))
                weight /= 4 ** t.tried[k]
                if weight > 0.02 and away:
                    out.append((weight, k, away))
        return out

    def explore(self, effort: float, least: float = 0.5) -> None:
        moods = self._moods()
        # Where conditions are long to solve, untouched runs teach more for the same time.
        limit = self.seconds + max(300.0, 100 * self.base_seconds)
        while self.effort < effort and self.seconds < limit:
            tests = self.active
            if not tests:
                return
            launch, score, chosen = self._choose(tests, moods)
            if launch is None or score < least:
                return
            self.say(f"trying {when(launch):%Y-%m-%d %H:%M} on {len(chosen)} tests …")
            for t in chosen:
                t.launches.append(launch)
            self.observe(launch, [t.name for t in chosen])
            for name, at in moods:
                if at == launch:
                    for t in chosen:
                        t.moods.add(name)

    def _choose(self, tests: list[Test], moods: list) -> tuple[int | None, float, list[Test]]:
        """The launch instant that teaches most, over all tests at once."""
        targets = {t.name: self._targets(t) for t in tests}
        candidates: dict[int, None] = {}
        for t in tests:
            for _, _, away in targets[t.name][:40]:
                wide = [p for p in away.pairs if p[1] - p[0] > t.span + AFTER and t.covered.at(p[0] + AFTER) is None]
                step = max(1, len(wide) // 6)
                for a, b in [*wide[:3], *wide[3::step]]:
                    candidates[a // SECOND * SECOND + AFTER] = None
                    if b - a > 2 * DAY:
                        candidates[a + (b - a) // 2] = None
        points = [at for _, at in moods]
        for i in range(1, 12):  # low-discrepancy points for what remains uncovered
            f, x, k = 0.5, 0.0, i
            while k:
                x, k, f = x + f * (k & 1), k >> 1, f / 2
            points.append(self.lo + int(x * (self.hi - self.lo)))
        if len(candidates) > 400:
            keep = list(candidates)
            candidates = dict.fromkeys(keep[:: len(keep) // 400 + 1])
        candidates.update(dict.fromkeys(points))
        names = defaultdict(list)
        for name, at in moods:
            names[at].append(name)
        best: tuple[float, int | None, list[Test]] = (0.0, None, [])
        hits_best: list[tuple[Test, tuple]] = []
        for x in candidates:
            score, chosen, hits = 0.0, [], []
            for t in tests:
                if any(abs(x - y) < t.span for y in t.launches):
                    continue  # tried already: whatever was hoped for did not happen
                s = 0.0
                got = set()
                for w, k, away in targets[t.name]:
                    if k in got:
                        continue
                    p = away.at(x)
                    if p and p[1] >= x + t.span:
                        s += w
                        got.add(k)
                fresh = t.covered.at(x) is None
                if fresh:
                    s += 0.3 / (1 + len(t.seen))
                if t.opaque or fresh:
                    for m in names[x]:
                        if m not in t.moods:
                            s += 1.0 if t.opaque else 0.4
                if s > 0.02:
                    chosen.append(t)
                    hits += [(t, k) for k in got]
                    score += s
            if score > best[0]:
                best, hits_best = (score, x, chosen), hits
        for t, k in hits_best:
            t.tried[k] += 1
        return best[1], best[0], best[2]

    # -- step 3: sweep ---------------------------------------------------------------

    def _unusual(self, t: Test, most: int = 400) -> list[int]:
        """Instants where a failure could begin, the most unusual circumstances first.

        The outcome of a test only changes when one of its conditions turns, and
        one trial is enough for each combination of their answers.  Conditions
        all seen true and false may still hide a failure that takes several of
        them at once: "it is the 30th of June" and "it is past noon".
        """
        turns: dict[tuple, tuple[list[int], tuple[float, float]]] = {}
        alike: dict[tuple, set[tuple]] = defaultdict(set)  # "today in HOLIDAYS" is one condition for each day
        for s in t.seen:
            for g in s.guards:
                sp, d = s.truth(g)
                share = sp.measure() / (self.hi - self.lo)
                if g["exact"] and 0 < share < 1:
                    kind = _key(g), len(sp.pairs), round(share, 4)
                    first = tuple(round((e + d) / MINUTE) for e in sp.pairs[0])
                    if first in alike[kind] or len(alike[kind]) >= 12:
                        continue
                    alike[kind].add(first)
                    turns.setdefault((kind, first), (
                        [e + d for p in sp.pairs for e in p], (-math.log2(1 - min(share, 1 - 1e-9)), -math.log2(share))))
        flats = sorted(turns.values(), key=lambda c: len(c[0]))[:60]
        points: dict[int, None] = {}
        for i, (flat, _) in enumerate(flats):
            for e in flat[:800]:
                points[e] = None
            if len(flat) <= 60:
                for other, _ in flats[i + 1:]:  # a rare circumstance, and the next turn of a common one
                    for e in flat:
                        k = bisect.bisect_right(other, e + SECOND)
                        if k < len(other):
                            points[other[k]] = None

        def answers(x: int) -> tuple[int, ...]:
            return tuple(bisect.bisect_right(flat, x) & 1 for flat, _ in flats)

        known = {answers(s.at) for s in t.seen}
        ranked = []
        for e in points:
            near = round(e / MINUTE) * MINUTE  # the same turn for all tests, wherever they are in the run
            x = (near if abs(e - near) < 2 * SECOND else e // SECOND * SECOND) + AFTER
            if self.lo + t.span < x < self.hi - HOUR:
                now = answers(x + SECOND)
                if now not in known:
                    known.add(now)
                    rare = [c[1][a] for c, a in zip(flats, now)]
                    ranked.append((sum(rare), x, rare.index(max(rare))))
        ranked.sort(key=lambda r: (-r[0], r[1]))
        first, then, often = [], [], defaultdict(int)
        for _, x, why in ranked:  # a few for each rare circumstance, then the others
            often[why] += 1
            (first if often[why] <= 4 else then).append(x)
        return (first + then)[:most]

    def untouched(self, x: int, names: Iterable[str], times: int = 3) -> dict[str, dict]:
        """Outcomes of an untouched run.  A failure counts only if it happens every time."""
        got = self.run("plain", x, names)["tests"]
        first, passed = dict(got), set()
        for _ in range(times - 1):
            bad = [n for n, t in got.items() if t["outcome"] not in GOOD]
            if not bad:
                break
            for n, t in self.run("plain", x, bad)["tests"].items():
                if n in bad and t["outcome"] in GOOD:
                    got[n] = t
                    passed.add(n)
        swayed = self._swayed(passed, x)
        got.update({n: first[n] for n in swayed})
        self.unstable |= passed - swayed
        return got

    def sweep(self, seconds: float) -> None:
        """Untouched runs, much cheaper than observed ones, for all that is not computed."""
        tests = {t.name: t for t in self.active if any(s.guards for s in t.seen) or t.opaque}
        everyone = [*tests, *self.unfollowed]
        if not everyone:
            return
        limit = self.seconds + seconds * min(1.0, self.max_runs / 40)
        edges: dict[int, set[str]] = defaultdict(set)
        rank: dict[int, int] = {}
        for t in tests.values():
            for i, x in enumerate(self._unusual(t)):
                edges[x].add(t.name)
                rank[x] = min(i, rank.get(x, i))
        first = sorted(edges, key=lambda x: (rank[x], -len(edges[x]), x))
        found: dict[str, int] = {}
        self.say(f"running {len(everyone)} tests untouched at other dates, for {limit - self.seconds:.0f} s at most …")
        for x in dict.fromkeys(x for pair in itertools.zip_longest(first, calendar_points(self.lo, self.hi)) for x in pair
                               if x is not None):
            if self.seconds > limit:
                break
            names = [n for n in everyone if n not in found and n not in self.unstable and x not in self.trials[n]
                     and (n not in tests or tests[n].covered.at(x) is None)]
            if x in edges and 4 * len(edges[x]) < len(names):
                names = [n for n in names if n in edges[x]]
            if not names:
                continue
            self.swept += 1
            for n, t in self.untouched(x, names).items():
                if n in self.unstable:
                    self._leave(n)
                    self.unfollowed.pop(n, None)
                    continue
                if n in tests:
                    here = Spans([(t["start"], t["start"] + 1)])
                    self._add(tests[n], Seen(t["start"], t["outcome"], t["error"], here, [], []))
                if t["outcome"] not in GOOD:
                    found[n] = x
                self.trials[n][x] = t
        hits: dict[int, list[str]] = defaultdict(list)
        for n, x in found.items():
            if n in self.tests:
                hits[x].append(n)
        for x, names in sorted(hits.items(), key=lambda kv: -len(kv[1])):
            self.say(f"{len(names)} tests fail on {when(x):%Y-%m-%d %H:%M:%S}: observing why …")
            seen = self.observe(x, names)
            for n in names:  # the observed failure replaces the bare one
                if n in seen and seen[n].outcome not in GOOD:
                    self.tests[n].seen = [s for s in self.tests[n].seen if s.guards or s.outcome in GOOD
                                          or s is seen[n]]

    # -- step 4: refine --------------------------------------------------------------

    def _transitions(self, t: Test) -> list[tuple[tuple, tuple]]:
        """Neighbouring known stretches with different outcomes."""
        out, prev = [], None
        for p in t.pieces():
            if prev is not None and p[1] > prev[1]:
                if (p[2].outcome in GOOD) != (prev[2].outcome in GOOD):
                    out.append((prev, p))
            if prev is None or p[1] > prev[1]:
                prev = p
        return out

    def _inside(self, t: Test, before: tuple, after: tuple) -> int | None:
        """Where to look between two stretches, or ``None`` when it is settled."""
        a, b = before[1], after[0]
        if b - a <= max(EXACT, t.span // 4):
            return None
        t.widths.append(b - a)
        crawling = t.lured = t.lured or len(t.widths) > 4 and b - a > t.widths[-5] // 2
        # The rarest condition that separates both sides is the likely cause: look on each side of it.
        g, f = self._blame(t, before, after)
        if g is not None and not crawling:
            for x in (f + AFTER, f - t.span - AFTER):
                if a < x < b and not any(abs(s.at - x) < min(t.span, AFTER) for s in t.seen):
                    return x
        flips: set[int] = set()
        turned: set[int] = set()
        for seen, side in ((before[2], a), (after[2], b)):
            for g in seen.guards:
                sp, d = seen.truth(g)
                edges = [e for p in _within(sp, a - d - SECOND, b - d + SECOND) for e in p]
                if g["op"] != "pin" or len(edges) < 200:
                    flips.update(e + d for e in edges if a - SECOND <= e + d < b - t.span)
                if g["op"] != "pin":
                    turned.update(e + d for e in edges)
        # Failing right after some condition turned: does it pass right before?
        for f in sorted(turned, reverse=True):
            x = f - t.span - AFTER
            if not crawling and b - t.span - 2 * AFTER <= f <= b and x > a \
                    and not any(abs(s.at - x) < t.span for s in t.seen):
                return x
        # A flip just tried on the wrong side is a dead end: look beyond it.
        useful = sorted(f for f in flips if f + AFTER + t.span < b and f + AFTER + t.offset > a)
        useful = [f for f in useful if not any(abs(s.at - f) < t.span + AFTER for s in t.seen)]
        if useful and not crawling:
            return useful[len(useful) // 2] // SECOND * SECOND + AFTER
        if b - a < 4 * t.span or b - a < MINUTE:
            return None
        return _round(a, b, t.span)

    def _earlier(self, t: Test) -> int | None:
        """The condition behind a failure may have turned before: check when."""
        into = [p for p in self._transitions(t) if p[1][2].outcome not in GOOD]
        if not into:
            return None
        before, after = into[0]
        g, _ = self._blame(t, before, after)
        if t.sooner > 6:
            return None
        if g is None:
            return self._gap(t, before[1])
        # Either it was true as long as the test passed, or it is true since the test fails.
        sp, d = (before if g["side"] else after)[2].truth(g)
        for a, b in sp.complement(self.lo - d, before[1] - d).pairs[:2000] if g["side"] else sp.pairs[:2000]:
            a, b = a + d, b + d
            x = a // SECOND * SECOND + AFTER
            if b >= before[1]:
                break
            if a > self.lo and b - a > t.span + AFTER and t.covered.at(x) is None \
                    and not any(abs(s.at - x) < t.span + AFTER for s in t.seen):
                t.sooner += 1
                return x
        return self._gap(t, before[1])

    @staticmethod
    def _gap(t: Test, end: int) -> int | None:
        """The first instant before ``end`` for which nothing is known."""
        if t.opaque or t.conflicts:
            return None
        for a, b in t.covered.complement(t.seen[0].at, end).pairs:
            if b - a > t.span + AFTER and not any(abs(s.at - a - AFTER) < t.span for s in t.seen):
                t.sooner += 1
                return a // SECOND * SECOND + AFTER
        return None

    def refine(self, effort: float, lured: bool = False) -> None:
        while self.effort < effort:
            wanted: dict[int, list[Test]] = defaultdict(list)
            for t in self.tests.values():
                if lured and not t.lured:
                    continue
                tr = self._transitions(t)
                for before, after in tr[:2]:
                    x = self._inside(t, before, after)
                    if x is not None:
                        wanted[x].append(t)
                        break
                else:
                    x = self._earlier(t) if tr else None
                    if x is not None:
                        wanted[x].append(t)
            if not wanted:
                return
            wanted = self._together(wanted)
            for x, tests in sorted(wanted.items(), key=lambda kv: -len(kv[1])):
                if self.effort >= effort:
                    return
                self.say(f"closing in: {when(x):%Y-%m-%d %H:%M:%S} on {len(tests)} tests …")
                self.observe(x, [t.name for t in tests])

    @staticmethod
    def _together(wanted: dict[int, list[Test]]) -> dict[int, list[Test]]:
        """One run for the tests that ask for almost the same instant."""
        out: dict[int, list[Test]] = {}
        first = None
        for x, tests in sorted(wanted.items()):
            if first is None or x - first > min(max(EXACT, t.span // 4) for t in tests) - AFTER:
                first = x
            out.setdefault(first, []).extend(tests)
        return out

    # -- step 5: conclude ------------------------------------------------------------

    def _blame(self, t: Test, before: tuple, after: tuple) -> tuple[dict | None, int]:
        """The condition whose flip separates two stretches, and its instant."""
        # A test that is not even loaded counts from the launch: the two sides may overlap a little.
        lo, hi = min(before[1], after[0]) - SECOND, max(before[1], after[0]) + SECOND
        best: tuple[tuple, dict, int] | None = None
        for seen, edge, side in ((before[2], before[1], 1), (after[2], after[0], 0)):
            for g in seen.guards:
                p = seen.piece(g, edge - side)
                if p is None or not lo <= p[side] <= hi or not self.lo < p[side] < self.hi - SECOND:
                    continue
                _, d = seen.truth(g)
                rank = (p[1] - p[0], g["op"] != "pin", side)  # the rarest condition explains best
                if best is None or rank > best[0]:
                    best = (rank, {**g, "side": side, "home": p[0] <= seen.at < p[1]}, p[side] - d)
        return (best[1], best[2]) if best else (None, after[0])

    def changes(self) -> list[Change]:
        out: list[Change] = []
        for t in self.tests.values():
            tr = self._transitions(t)
            if not tr:
                continue
            pieces = t.pieces()
            bad = Spans([(a, b) for a, b, s in pieces if s.outcome not in GOOD])
            into = [p for p in tr if p[1][2].outcome not in GOOD]
            before, after = into[0] if into else tr[0]
            g, at = self._blame(t, before, after)
            exact = after[0] - before[1] <= max(EXACT, t.span // 4) and not t.conflicts
            if t.lured and not exact:
                g, at = None, after[0]
            c = Change(t.name, at, None, before[2].outcome, after[2].outcome, exact, start=after[0],
                       last=before[1])
            leaving = next((q for q in tr if q[0][0] >= after[0]), None)
            if leaving is not None:
                c.until = self._blame(t, *leaving)[1]
                unknown = t.covered.complement(after[0], max(after[0], leaving[1][0])).pairs
                c.until_known = not t.opaque and not t.conflicts and all(
                    b - a <= max(EXACT, t.span // 4) for a, b in unknown)
                if not c.until_known:
                    c.until = leaving[1][0]
            if g is None and after[0] > before[1]:
                c.exact = False
            if g is not None:
                f = _where(g["frames"])
                c.condition, c.file, c.line, c.function = g["expr"], f[0], f[1], f[2]
                if "ends" in g:  # many conditions at the same place
                    c.condition = g["ends"][g["side"]] if g["home"] else f"one of {g['count']} conditions such as " + g["expr"]
                if g["op"] == "ok" and c.error:
                    c.condition += " can no longer be computed"
            elif t.opaque:
                c.condition = " (" + "; ".join(t.opaque.values()) + ")"
            c.error = after[2].error
            c.failing_share = bad.measure() / (self.hi - self.lo)
            c.stretches, c.all_known = len(into), t not in self.active
            out.append(c)
        out.sort(key=lambda c: (c.at, c.test))
        return out

    def confirm(self, changes: list[Change], budget: int = 40) -> None:
        """Untouched runs on both sides of each announced instant."""
        groups: dict[tuple[int, int], list[Change]] = defaultdict(list)
        for c in changes:
            groups[c.last // MINUTE, c.start // MINUTE].append(c)
        for same in groups.values():
            if budget < 2:
                return
            budget -= 2
            names = [c.test for c in same]
            edge = min(c.last for c in same)
            room = max(self.tests[n].span if n in self.tests else self.lengths.get(n, 0) for n in names) + 5 * SECOND
            self.say(f"confirming {when(same[0].at):%Y-%m-%d %H:%M:%S} on {len(names)} tests, untouched …")
            before = self.untouched(edge - room, names)
            after = self.untouched(max(c.start for c in same) + AFTER, names)
            for c in same:
                a, b = before.get(c.test, {}), after.get(c.test, {})
                if a and b:
                    c.confirmed = (a["outcome"] == c.before and b["outcome"] == c.after
                                   and {c.before, c.after} == {"passed", "failed"})
                if c.confirmed and b.get("error"):
                    c.error = b["error"]

    def sample(self, names: list[str], looks: int, steps: int, times: int = 1, sure: int = 0) -> list[Change]:
        """Tests that cannot be observed: tried at a few dates, then bisected, untouched.

        ``times``: how often a test must fail at a same date, and never pass, to be
        said to fail there; ``sure``: how often at the date that is announced.
        """
        bad: dict[str, dict] = {}
        fails: dict[str, dict[int, dict]] = defaultdict(dict)
        if not names:
            return []
        points = sorted(at for name, at in self._moods()
                        if name in ("new year", "29 february", "mid-term", "after 2038", "horizon"))
        last, first = dict.fromkeys(names, self.lo), dict.fromkeys(names, self.hi)
        good: dict[str, set[int]] = {n: {self.lo} for n in names}

        def note(n: str, x: int, t: dict) -> None:
            if t["outcome"] in GOOD:
                good[n].add(x)
            else:
                fails[n][x] = t
                if x < first[n]:
                    first[n], bad[n] = x, t
            last[n] = max(y for y in good[n] if y < first[n])

        def probe(x: int, only: list[str], times: int) -> None:
            for n, t in self.untouched(x, only, times).items():
                note(n, x, t)

        def close_in(times: int) -> None:
            for _ in range(steps):
                open_ = [n for n in bad if first[n] - last[n] > max(MINUTE, 3 * room)]
                if not open_ or self.seconds > limit:
                    break
                x = _round(last[open_[0]], first[open_[0]], room)
                self.say(f"closing in: {when(x):%Y-%m-%d %H:%M:%S} on tests that cannot be observed …")
                probe(x, [n for n in open_ if last[n] < x < first[n]], times)

        for n in names:
            for x, t in self.trials[n].items():
                if times == 1 or t["outcome"] in GOOD:
                    note(n, x, t)
        # A stochastic probe may repeat each failing case many times. Allow
        # room to refine a replacement bracket after a disconfirming replay.
        # The shared time and process limits still apply to every attempt.
        limit = self.seconds + max(120.0 if sure else 60.0, 20 * self.base_seconds)
        for x in points[:looks]:
            self.say(f"trying {len(names)} tests that cannot be observed on {when(x):%Y-%m-%d} …")
            probe(x, [n for n in names if x < first[n]] or names, times)
        room = int(self.base_seconds * SECOND) + 3 * SECOND
        close_in(times)
        doubt = set(bad) if sure else set()
        while doubt:
            # A test that fails nine times out of ten may have failed each time so far: look further.
            for n in list(doubt):
                x = first[n]
                t = self.untouched(x, [n], sure).get(n)
                if t is None or t["outcome"] not in GOOD:
                    doubt.discard(n)
                    continue
                good[n].add(x)
                later = [y for y in fails[n] if y > x]
                if later:
                    first[n] = min(later)
                    bad[n], last[n] = fails[n][first[n]], max(y for y in good[n] if y < first[n])
                else:
                    doubt.discard(n)
                    del bad[n]
            if doubt:
                close_in(sure)
        return [Change(n, first[n], None, self.today[n], t["outcome"], False, error=t["error"], confirmed=True,
                       start=first[n], last=last[n]) for n, t in bad.items()]

    def _wavers(self, name: str, x: int, times: int = 20) -> bool:
        """Whether a test both passes and fails, untouched, at a same date."""
        seen: set[bool] = set()
        limit = self.seconds + 60.0
        for _ in range(times):
            seen.add(self.run("plain", x, [name])["tests"].get(name, {}).get("outcome") in GOOD)
            if len(seen) > 1 or self.seconds > limit:
                break
        return len(seen) > 1

    def by_chance(self, changes: list[Change]) -> list[Change]:
        """A test that passes or fails by chance may also, from some date on, always fail."""
        sure = {c.test: c for c in changes
                if c.confirmed is not False and (c.exact or c.test not in self.unstable and not (
                    c.test in self.tests and "dice" in self.tests[c.test].opaque))}
        doubt = {c.test for c in changes} - set(sure)
        found = []
        computed = {c.test: c for c in changes}
        for c in self.sample(sorted((self.unstable | doubt) - set(sure)), 5, 40, times=5, sure=10):
            if c.test in computed:
                known = computed[c.test]
                c.condition, c.file, c.line, c.function = known.condition, known.file, known.line, known.function
            found.append(c)
            sure[c.test] = c
            if c.test in self.aside and c.test not in self.unfollowed:
                test = self.tests[c.test] = self.aside[c.test]
                test.opaque.setdefault("dice", "passes or fails by chance at some dates")
        # What was seen to fail and no longer does: our fault, or one of those tests?
        for c in changes:
            if c.test in doubt - set(sure) - self.unstable and self._wavers(c.test, c.start + AFTER):
                self.unstable.add(c.test)
        for n in self.unstable & set(sure):
            sure[n].chance = True
        self.unstable -= set(sure)
        settled = self.unstable | {c.test for c in found}
        return [c for c in changes if c.test not in settled] + found

    def aftermath(self, changes: list[Change], budget: int = 20) -> None:
        """Failures whose end is not known: do they last?  Tried two days later, and at the very end."""
        groups: dict[int, list[Change]] = defaultdict(list)
        open_ = [c for c in changes if c.after not in GOOD and c.confirmed is not False and not c.until
                 and not c.all_known]
        for c in open_:
            groups[c.start // (6 * HOUR) * 6 * HOUR + 2 * DAY + 7 * HOUR].append(c)
        for x, same in [*sorted(groups.items(), key=lambda kv: -len(kv[1]))[:budget], (self.hi - DAY, open_)]:
            same = [c for c in same if c.start < x < self.hi and not c.until]
            if not same:
                continue
            self.say(f"does it last? {when(x):%Y-%m-%d %H:%M} on {len(same)} tests, untouched …")
            got = self.run("plain", x, [c.test for c in same])["tests"]
            for c in same:
                if got.get(c.test, {}).get("outcome") in GOOD:
                    c.until = got[c.test]["start"]

    # -- step 6: instants that pass while a test runs ----------------------------------

    def _slits(self, t: Test) -> list[dict]:
        """The same, where each reading has its own condition: a slit in what is accounted for."""
        if t.opaque or t.conflicts:
            return []
        slits = [(a, b) for a, b in t.covered.complement(self.lo, self.hi).pairs[:4000]
                 if self.lo + t.span < a and b < self.hi - t.span and b - a < t.span]
        for a, b in slits[:3]:
            # The instant in question follows the last start before the slit by less than the test: the roundest.
            # It comes before the end of the slit if the first reading was made while the file was loaded.
            at = next((r for u in (DAY, HOUR, 15 * MINUTE, MINUTE, SECOND)
                       if (r := -(-a // u) * u) <= a + t.span), b)
            before = next((p for p in t.pieces() if p[1] == a), None)
            after = next((p for p in t.pieces() if p[0] == b), None)
            if before is None or after is None:
                continue
            g, _ = self._blame(t, before, after)
            return [{"at": at, "count": len(slits), "length": t.covered.measure(), "before": at - b, "after": at - a,
                     "expr": g["expr"] if g else "", "frames": g["frames"] if g else ()}]
        return []

    def straddle(self, changes: list[Change], tries: int = 12) -> None:
        """No date shows these failures: the clock has to turn between two readings of a same test."""
        known = {c.test for c in changes} | self.unstable
        groups: dict[int, list[tuple[Test, dict]]] = defaultdict(list)
        for t in self.tests.values():
            if t.name not in known:
                t.torn += self._slits(t)
                for tear in {(d["at"], d.get("reading")): d for d in t.torn[:3]}.values():
                    groups[tear["at"]].append((t, tear))
        limit = self.seconds + max(30.0, 20 * self.base_seconds)
        for x, same in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:12]:
            todo = {t.name: (t, tear) for t, tear in same if t.name not in known}
            if todo:
                self.say(f"letting {when(x):%Y-%m-%d %H:%M:%S} pass during {len(todo)} tests, untouched …")
            failed: dict[str, tuple[int, str]] = {}
            most = dict.fromkeys(todo, 1 << 30)  # readings that each test makes
            order = {n: self._turning(tear) for n, (_, tear) in todo.items()}
            for _ in range(tries):
                turns = {n: next((k for k in order[n] if k <= most[n]), None) for n in todo if n not in failed}
                turns = {n: k for n, k in turns.items() if k is not None}
                if not turns or self.seconds > limit:
                    break
                for n, got in self._turned(x, turns).items():
                    if got["outcome"] not in GOOD:
                        failed[n] = turns[n], got["error"]
                    if got.get("read", 0) >= turns[n]:
                        todo[n][0].crossed = True
                    else:
                        most[n] = got.get("read", 0)
            if not failed:
                continue
            # The same pause at an ordinary instant must do no harm, and the failure must come back.
            turns = {n: k for n, (k, _) in failed.items()}
            away = 630 * SECOND + SECOND // 2
            runs = [(self._turned(y, turns), good) for y, good in ((x - away, True), (x + away, True), (x, False))]
            for n, (_, error) in failed.items():
                if all((got.get(n, {}).get("outcome") in GOOD) is good for got, good in runs):
                    known.add(n)
                    tear = todo[n][1]
                    f = _where(tear["frames"])
                    self.torn.append(Torn(n, x, tear["length"] // tear["count"], tear["after"] - tear["before"],
                                          tear["before"] < 0, tear["expr"], f[0], f[1], error))
        self.torn.sort(key=lambda t: (-t.width / t.every, t.test))

    def _turned(self, x: int, turns: dict[str, int]) -> dict[str, dict]:
        """An untouched run in which the clock reaches ``x`` at the given reading of each test."""
        aim = {n: (x, k, 0 if k == 1 else max(self.lengths.get(n, 0), 1000)) for n, k in turns.items()}
        return self.run("plain", x - 30 * SECOND, aim, aim)["tests"]

    @staticmethod
    def _turning(tear: dict) -> Iterator[int]:
        """At which reading the clock should turn: the one observed, then its neighbours."""
        if tear["before"] < 0:  # the first reading was made while the file was loaded
            yield 1
            return
        k = max(tear.get("reading") or 2, 2)  # pytest and the plugins may read the clock a few times more, or less
        yield k
        for d in range(1, 60):
            yield k + d
            if k - d > 1:
                yield k - d

    # -- everything ------------------------------------------------------------------

    def scan(self) -> "Report":
        changes: list[Change] = []
        try:
            self.baseline()
            self.sweep(self.seconds)
            self.explore(self.effort + (self.max_runs - self.effort) // 2)
            self.sweep(max(20.0, self.seconds))
            self.refine(max(self.max_runs, self.effort + 12))
            if self.effort < self.max_runs:  # the conditions that were reached last
                self.explore(self.max_runs, least=2.0)
                self.refine(self.max_runs + 4)
            self.refine(self.effort + 12, lured=True)  # those only have trials to rely on
            changes = self.changes()
            self.confirm(changes)
            sampled = self.sample(list(self.unfollowed), 5, 20)
            for change in sampled:
                change.confirmed = None
            changes += sampled
            self.confirm(sampled)
            changes = self.by_chance(changes)
            self.aftermath(changes)
            self.straddle(changes)
            return Report(self, changes)
        except Exhausted as exc:
            self.incomplete = str(exc)
            return Report(self, changes)
        finally:
            if not self.keep:
                shutil.rmtree(self.dir, ignore_errors=True)


def _length(us: int) -> str:
    for name, unit in (("year", 365 * DAY), ("day", DAY), ("hour", HOUR), ("minute", MINUTE)):
        if us >= 0.9 * unit:
            n = round(us / unit)
            return f"{n} {name}{'s' * (n > 1)}" if n > 1 else name
    return f"{us / SECOND:.0f} s"


def _odds(n: float) -> str:
    """Two digits are enough, and more than is known."""
    if n < 100:
        return f"{max(n, 1):.0f}"
    size = 10 ** (len(str(int(n))) - 2)
    return f"{round(n / size) * size:,}"


def _starts(unit: str, a: int, b: int) -> list[int]:
    """The years, months, days or hours (UTC) that start between two instants."""
    if unit in ("day", "hour"):
        step = DAY if unit == "day" else HOUR
        return list(range(a // step * step + step, b + 1, step))
    year, out = when(a).year, []
    while True:
        for month in range(1, 13 if unit == "month" else 2):
            r = int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp()) * SECOND
            if r > b:
                return out
            if r > a:
                out.append(r)
        year += 1


def _round(a: int, b: int, room: int) -> int:
    """Where to look between two outcomes when no condition helps.

    Changes in code that cannot be followed often happen at round instants: the
    start of a year first, then of a month, of a day, of an hour.
    """
    for unit in ("year", "month", "day", "hour"):
        starts = _starts(unit, a, b)
        between = [r for r in starts if r + AFTER + room < b]
        if between:
            return between[len(between) // 2] + AFTER
        if starts and a < starts[-1] - room - AFTER:  # changed since that instant: at it?
            return starts[-1] - room - AFTER
    return (a + b) // 2


def _within(sp: Spans, lo: int, hi: int) -> list[tuple[int, int]]:
    """Intervals meeting ``[lo, hi)``, reduced to the ends that lie inside."""
    i = max(0, bisect.bisect_right(sp.pairs, lo, key=lambda p: p[0]) - 1)
    out = []
    for a, b in sp.pairs[i:]:
        if a >= hi:
            break
        ends = tuple(e for e in (a, b) if lo <= e < hi)
        if ends:
            out.append(ends)
    return out  # type: ignore[return-value]


def shim_tz_changes(lo: int, hi: int) -> list[int]:
    """Instants, between the bounds, when the local UTC offset changes."""
    out, step = [], 7 * DAY
    a, off = lo, time.localtime(lo // SECOND).tm_gmtoff
    while a + step < hi and len(out) < 2:
        o = time.localtime((a + step) // SECOND).tm_gmtoff
        if o != off:
            x, y = a, a + step
            while y - x > SECOND:
                m = (x + y) // 2
                if time.localtime(m // SECOND).tm_gmtoff == off:
                    x = m
                else:
                    y = m
            out.append(y // SECOND * SECOND + 30 * MINUTE)
            off = o
        a += step
    return out


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------


class Report:
    def __init__(self, s: Scanner, changes: list[Change]):
        self.scanner, self.changes = s, changes
        self.failing = sum(o not in GOOD for o in s.today.values())
        tests = [t for t in s.tests.values() if t.name not in s.unstable]
        self.sampled = [t for t in tests if t.opaque or t.conflicts]
        tests = [t for t in tests if not t.opaque and not t.conflicts]
        self.blind = [t for t in tests if not any(x.guards for x in t.seen)]
        tests = [t for t in tests if t not in self.blind]
        self.proved = [t for t in tests if not t.covered.complement(s.lo, s.hi).pairs]
        self.partial = [t for t in tests if t not in self.proved]

    @property
    def will_fail(self) -> list[Change]:
        return [c for c in self.changes if c.before == "passed" and c.after == "failed" and c.confirmed is True]

    def windows(self) -> dict:
        """Known failing launch intervals. Never fill gaps between observations."""
        s = self.scanner
        out = {}
        for t in s.tests.values():
            spans = Spans((max(s.lo, a), min(s.hi, b)) for a, b, piece in t.pieces()
                          if piece.outcome == "failed")
            if spans:
                out[t.name] = [[when(a).isoformat(), when(b).isoformat()] for a, b in spans]
        return out

    def as_json(self) -> dict:
        s = self.scanner
        width = s.hi - s.lo
        return {
            "incomplete": s.incomplete, "launches": s.budget.used,
            "windows": self.windows(),
            "sampled_failures": {name: [when(at).isoformat() for at, trial in sorted(points.items())
                                        if trial["outcome"] == "failed"]
                                 for name, points in s.trials.items()
                                 if any(t["outcome"] == "failed" for t in points.values())},
            "largest_gap_us": {t.name: max(b-a for a, b in t.covered.complement(s.lo, s.hi).pairs)
                               for t in self.partial},
            "from": when(s.lo).isoformat(), "to": when(s.hi).isoformat(),
            "tests": len(s.today), "failing_today": self.failing,
            "changes": [c.as_json() for c in self.changes],
            "fail_when_an_instant_passes_during_the_test": [t.as_json() for t in s.torn],
            "never_look_at_the_clock": len(self.blind),
            "proved_over_whole_period": len(self.proved),
            "partially_proved": {t.name: min(math.nextafter(1.0, 0.0), t.covered.measure() / width)
                                  for t in self.partial},
            "sampled_only": {t.name: "; ".join(t.opaque.values()) or "contradictory outcomes"
                             for t in self.sampled},
            "not_followable": s.unfollowed, "unstable": sorted(s.unstable),
            "runs": s.runs, "seconds": round(s.seconds, 1), "suite_seconds": round(s.base_seconds, 1),
            "log": s.log,
        }

    def __str__(self) -> str:
        s = self.scanner
        lines = []
        sure = [c for c in self.changes if c.confirmed is True]
        doubt = [c for c in self.changes if c.confirmed is False]
        horizon = f"{when(s.hi):%Y-%m-%d}"
        root = (s.cwd or os.getcwd()).rstrip("/") + "/"
        if sure:
            lines.append(f"{len(sure)} of {len(s.today)} tests will change outcome before {horizon}:")
        else:
            lines.append(f"No test was found to change outcome before {horizon}.")
        for c in sure:
            lines += ["", *self._change(c)]
        for c in self.changes:
            if c.confirmed is None:
                lines.append(f"Unverified prediction: {c.test} at {when(c.at)}")
        if s.incomplete:
            lines.insert(0, f"Incomplete scan: {s.incomplete}")
        if doubt:
            lines += ["", f"{len(doubt)} more changed under observation, but not in an untouched run "
                          "(a failure by chance, or an error of this tool):"]
            lines += [f"  {c.test}  ({when(c.at):%Y-%m-%d %H:%M:%S})" for c in doubt]
        if s.torn:
            lines += ["", f"{len(s.torn)} {'tests fail' if len(s.torn) > 1 else 'test fails'} if the clock turns at the wrong moment, which trying dates would not show:"]
            for t in s.torn:
                since = "the loading of the file and the test" if t.loading else "two clock readings of the test"
                lines += ["", t.test, f"    seen to fail, untouched, when {when(t.at):%Y-%m-%d %H:%M:%S %Z} falls between {since}",
                          f"    because {t.condition}  ({os.path.relpath(t.file, s.cwd or os.getcwd())}:{t.line})",
                          f"    error   {t.error.strip().splitlines()[0].removeprefix(root)[:160] if t.error else ''}",
                          f"    the two readings were {t.width / SECOND:.3g} s apart; such instants come every "
                          f"{_length(t.every)} on average: about one run in {_odds(t.every / max(t.width, 1))}"]
        lines += ["", f"What this rests on ({len(s.today)} tests):"]
        width = s.hi - s.lo

        def row(n: int, text: str) -> None:
            if n:
                lines.append(f"  {n:5d}  {text}")

        row(len(self.blind), "never look at the clock, or only to measure durations")
        torn = [t for t in self.proved if t.torn]
        row(len(self.proved) - len(torn), "look at the date, and every instant of the period is accounted for")
        for crossed, fate in ((True, "one of these was tried"), (False, "none of these was tried")):
            row(sum(t.crossed is crossed for t in torn), "look at the date, and every instant is accounted for except "
                f"those that fall between two of their clock readings: {fate}")
        if self.partial:
            mean = sum(t.covered.measure() for t in self.partial) / len(self.partial) / width
            coverage = f"{mean:.0%}" if mean < .995 else "over 99% but incomplete"
            row(len(self.partial), f"look at the date, {coverage} of the period accounted for on average")
        dice = sum("dice" in t.opaque for t in self.sampled)
        row(dice, "depend on chance: what is computed only holds for the values drawn that day, so sampled as well")
        row(len(self.sampled) - dice, "give the time to code that cannot be followed: only sampled")
        row(len(s.unfollowed), "behave differently when observed, or do not run at every date: only sampled")
        row(len(s.unstable), "pass or fail by chance at a same date; none was found to always fail some day")
        row(self.failing, "already failing today, left aside")
        if s.swept:
            lines.append(f"Whatever could not be computed was also run, untouched, at up to {s.swept} other dates.")
        lines.append(f"{s.runs['observe']} observed and {s.runs['plain']} untouched runs, "
                     f"{s.seconds:.0f} s (one run of the suite: {s.base_seconds:.0f} s)")
        return "\n".join(lines)

    def _change(self, c: Change) -> list[str]:
        root = (self.scanner.cwd or os.getcwd()).rstrip("/") + "/"
        verb = "FAILS" if c.after not in GOOD else c.after
        text = f"{when(c.at):%Y-%m-%d %H:%M:%S %Z}"
        vague = not c.exact and not c.file  # no followed condition explains it
        since = (f"some time after {when(c.last):%Y-%m-%d %H:%M:%S} and before" if vague else
                 "from" if c.exact else "probably from")
        now = f"{c.before} now, {'FAILS' if c.before in GOOD else 'passes'} by chance at some dates, repeatedly" if c.chance \
            else f"{c.before} now,"
        out = [c.test, f"    {now} {verb} {since} {text}"]
        if c.until and not c.until_known:
            out[-1] += f"; {c.before} again on {when(c.until):%Y-%m-%d %H:%M:%S %Z}, unknown in between"
        elif c.until:
            more = f", {'' if c.all_known else 'at least '}{c.stretches} such stretches" if c.stretches > 1 else ""
            out[-1] += f" until {when(c.until):%Y-%m-%d %H:%M:%S %Z}{more}"
        if vague:
            out.append("    because of code that cannot be followed: found by trial" + c.condition)
        elif not c.exact:
            out.append(f"    observed: {c.before} until {when(c.last):%Y-%m-%d %H:%M:%S}, "
                       f"{c.after} from {when(c.start):%Y-%m-%d %H:%M:%S}, not tried in between")
        if c.condition and not vague:
            at = f"  ({c.file.removeprefix(root)}:{c.line})" if c.file else ""
            out.append(f"    because {c.condition}{at}")
        if c.error:
            first = c.error.strip().splitlines()
            out.append(f"    error   {first[0].removeprefix(root)[:160]}")
        if c.start > c.last:
            out.append(f"    launch uncertainty: {(c.start - c.last) / SECOND:.6g} s")
        if c.confirmed:
            out.append("    confirmed by untouched runs before and after")
        return out


def scan(command: list[str], **options: Any) -> Report:
    return Scanner(command, **options).scan()


__all__ = ["scan", "Scanner", "Report", "Change", "ScanError", "sys"]
