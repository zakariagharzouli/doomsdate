"""Differential fuzzing against an independent clock simulator.

A random program is generated; ``ephemerides.timeline`` computes its whole
future over a random window.  A *separate process that never imports
ephemerides* then replays the untouched program under ``time-machine`` (which
patches CPython's clock in C) one microsecond before and at every boundary, in
the middle of periods, and at random instants.  Any difference is a bug.

    python bench/fuzz.py --programs 400 --seed 1 --jobs 4
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
ZONES = ["UTC", "Europe/Paris", "America/New_York", "Australia/Lord_Howe", "Africa/Casablanca",
         "Asia/Kolkata", "America/Havana", "Pacific/Apia"]
HEADER = """import functools, hashlib, json, operator, re, struct, time, calendar, math
from decimal import Decimal
from fractions import Fraction
from pathlib import PurePosixPath
from datetime import datetime, date, timedelta, timezone, time as dtime
from zoneinfo import ZoneInfo
Z = ZoneInfo({zone!r})
class Held:
    # read back by native code, through the methods it calls
    def __init__(self, v): self.v = v
    def __str__(self): return str(self.v)
    def __repr__(self): return "<" + str(self.v) + ">"
    def __len__(self): return abs(self.v) % 50
    def __index__(self): return self.v
    def __float__(self): return float(self.v)
    def __getitem__(self, k): return str(self.v)
UTC = timezone.utc
"""


class Gen:
    """Typed random expressions; ``d`` bounds the depth."""

    def __init__(self, rng: random.Random, year: int):
        self.r, self.y = rng, year

    def pick(self, d: int, leaves: list, rest: list) -> str:
        f = self.r.choice(leaves if d <= 0 or not rest else leaves + rest * 2)
        return f() if callable(f) else f

    def const_dt(self) -> str:
        r = self.r
        return (f"datetime({self.y + r.randint(-1, 2)}, {r.randint(1, 12)}, {r.randint(1, 28)}, "
                f"{r.choice([0, 0, r.randint(0, 23)])}, {r.choice([0, 30])}")

    def rebuilt(self, x: str, kind: str) -> str:
        """Taken apart and put together again, as date libraries do."""
        k = self.r.randint(3, 7)
        fields = ", ".join(f"n.{u}" for u in ("year", "month", "day", "hour", "minute", "second",
                                              "microsecond")[:k])
        if kind == "aware":
            fields += ", 0" * (7 - k) + self.r.choice([", n.tzinfo", ", Z", ", n.tzinfo, fold=n.fold", ", UTC"])
        return f"(lambda n: datetime({fields}))({x})"

    def twice(self, d: int) -> str:
        """Seconds between two dates that move together, for thresholds as in "3 hours ago"."""
        r = self.r
        near = lambda x: r.choice([  # noqa: E731
            f"(lambda n: datetime(n.year, n.month, n.day, {r.randint(0, 23)}))({x})",
            f"(lambda n: datetime.combine(n.date(), dtime({r.randint(0, 23)}, 15)))({x})",
            f"(lambda n: datetime.combine(n.date() + timedelta(days={r.randint(-2, 2)}), n.time()))({x})",
            f"(lambda n: n.replace(year=n.year + 0, month=n.month, day=n.day))({x})",
            f"(lambda d: datetime(d.year, d.month, d.day))(({x} + timedelta(hours={r.randint(1, 60)})).date())",
            f"{x}.replace(hour={r.randint(0, 23)}, minute=0)"])
        if r.random() < .5:
            a, b = near("datetime.now()"), r.choice(["datetime.now()", near("datetime.now()"), self.ndt(d - 1)])
        else:
            zone = r.choice(["UTC", "Z"])
            a = f"{near('datetime.now(' + zone + ').replace(tzinfo=None)')}.replace(tzinfo={zone})"
            b = r.choice([f"datetime.now({zone})", "datetime.now(Z)", self.adt(d - 1)])
        return f"({a} - {b}).total_seconds()"

    def ndt(self, d: int) -> str:
        return self.pick(d, ["datetime.now()", "datetime.utcnow()", "datetime.today()"], [
            lambda: f"({self.ndt(d - 1)} {self.r.choice('+-')} {self.td(d - 1)})",
            lambda: f"{self.ndt(d - 1)}.replace(hour=0, minute=0, second=0, microsecond=0)",
            lambda: f"{self.ndt(d - 1)}.replace(day={self.r.choice([1, 28, 29, 30, 31])})",
            lambda: f"{self.ndt(d - 1)}.replace(month={self.r.randint(1, 12)})",
            lambda: self.rebuilt(self.ndt(0), "datetime"),
            lambda: f"{self.ndt(d - 1)}.replace(microsecond=0)",
            lambda: f"datetime(*time.localtime()[:{self.r.randint(3, 6)}])",
            lambda: f"datetime(*{self.ndt(d - 1)}.timetuple()[:{self.r.randint(3, 6)}])",
            lambda: f"datetime({self.y}, {self.r.randint(1, 12)}, {self.r.randint(1, 28)}, *{self.ndt(0)}.timetuple()[3:6])",
            lambda: f"(lambda n: datetime(n.year, n.month, {self.r.randint(1, 28)}, n.hour, 30))({self.ndt(d - 1)})",
            lambda: f"datetime({self.date(0)}.year, {self.r.randint(1, 12)}, {self.r.randint(1, 28)}, 12)",
            lambda: f"{self.ndt(d - 1)}.replace(hour={self.r.randint(0, 23)})",
            lambda: f"{self.ndt(d - 1)}.replace(year={self.y + self.r.randint(0, 3)})",
            lambda: f"datetime.fromtimestamp({self.fl(0)})",
            lambda: f"datetime.combine({self.date(d - 1)}, dtime({self.r.randint(0, 23)}, 30))",
            lambda: f"{self.adt(d - 1)}.replace(tzinfo=None)",
            lambda: self.const_dt() + ")",
        ])

    def adt(self, d: int) -> str:
        return self.pick(d, ["datetime.now(UTC)", "datetime.now(Z)", "datetime.now(tz=Z)"], [
            lambda: f"({self.adt(d - 1)} {self.r.choice('+-')} {self.td(d - 1)})",
            lambda: f"{self.adt(d - 1)}.astimezone({self.r.choice(['Z', 'UTC'])})",
            lambda: f"{self.adt(d - 1)}.replace(hour=0, minute=0, second=0, microsecond=0)",
            lambda: self.rebuilt(self.adt(0), "aware"),
            lambda: f"datetime.fromtimestamp({self.fl(0)}, Z)",
            lambda: f"{self.ndt(d - 1)}.replace(tzinfo={self.r.choice(['Z', 'UTC'])})",
            lambda: self.const_dt() + f", tzinfo={self.r.choice(['Z', 'UTC'])})",
        ])

    def date(self, d: int) -> str:
        return self.pick(d, ["date.today()"], [
            lambda: f"{self.ndt(d - 1)}.date()",
            lambda: f"{self.adt(d - 1)}.date()",
            lambda: f"({self.date(d - 1)} + timedelta(days={self.r.randint(-400, 400)}))",
            lambda: f"({self.date(d - 1)} - timedelta(days={self.date(d - 1)}.weekday()))",
            lambda: f"{self.date(d - 1)}.replace(day={self.r.choice([1, 1, 29, 30, 31])})",
            lambda: f"date({self.date(d - 1)}.year, {self.r.randint(1, 12)}, {self.r.randint(1, 28)})",
            lambda: f"{self.date(d - 1)}.replace(year={self.date(d - 1)}.year + 1)",
            lambda: f"date({self.y + self.r.randint(0, 2)}, {self.r.randint(1, 12)}, {self.r.randint(1, 28)})",
        ])

    def td(self, d: int) -> str:
        r = self.r
        return self.pick(d, [lambda: f"timedelta(days={r.randint(-40, 40)})",
                             lambda: f"timedelta(hours={r.randint(1, 60)}, minutes={r.randint(0, 59)})"], [
            lambda: f"({self.ndt(d - 1)} - {self.ndt(d - 1)})",
            lambda: f"({self.adt(d - 1)} - {self.adt(d - 1)})",
            lambda: f"({self.date(d - 1)} - {self.date(d - 1)})",
            lambda: f"abs({self.td(d - 1)})",
            lambda: f"timedelta(days={self.date(d - 1)}.day)",
            lambda: f"({self.td(d - 1)} % timedelta(days={r.randint(2, 30)}))",
        ])

    def fl(self, d: int) -> str:
        return self.pick(d, ["time.time()", "datetime.now(UTC).timestamp()"], [
            lambda: f"{self.td(d - 1)}.total_seconds()",
            lambda: f"{self.ndt(d - 1)}.timestamp()",
            lambda: f"{self.adt(d - 1)}.timestamp()",
            lambda: f"({self.fl(d - 1)} / {self.r.choice([3600, 86400, 7.5])})",
            lambda: f"({self.fl(d - 1)} % {self.r.choice([86400, 604800])})",
            lambda: f"({self.fl(d - 1)} - {self.r.randint(1, 10 ** 6)})",
        ])

    def coarse(self, d: int) -> str:
        """An integer that changes at most hourly."""
        r = self.r
        return self.pick(d, [lambda: f"{self.date(0)}.year", lambda: f"{self.date(0)}.month",
                             lambda: f"{self.date(0)}.day", lambda: f"{self.date(0)}.weekday()"], [
            lambda: f"{self.date(d - 1)}.{r.choice(['year', 'month', 'day', 'weekday()', 'isoweekday()', 'toordinal()', 'isocalendar()[1]', 'timetuple().tm_yday'])}",
            lambda: f"{self.ndt(d - 1)}.{r.choice(['hour', 'day', 'month', 'weekday()'])}",
            lambda: f"{self.adt(d - 1)}.{r.choice(['hour', 'day', 'month', 'weekday()'])}",
            lambda: f"{self.ndt(d - 1)}.timetuple().{r.choice(['tm_hour', 'tm_mday', 'tm_mon', 'tm_wday'])}",
            lambda: f"({self.ndt(d - 1)}.replace(microsecond=0) {r.choice('+-')} {self.td(0)}).{r.choice(['hour', 'day', 'weekday()'])}",
            lambda: f"({self.ndt(d - 1)}.replace(microsecond=0) + timedelta(days={self.coarse(0)} % 9)).{r.choice(['hour', 'weekday()'])}",
            lambda: f"{self.ndt(d - 1)}.{r.choice(['minute', 'hour', 'isocalendar()[1]', 'timetuple().tm_yday'])}",
            lambda: f"{self.td(d - 1)}.days",
            lambda: f"(int({self.twice(d)}) // {r.choice([600, 3600, 86400])})",
            lambda: f"({self.td(d - 1)}.seconds // {r.choice([3600, 7200, 21600])})",
            lambda: f"int({self.td(d - 1)}.total_seconds() // 86400)",
            lambda: f"int({self.fl(d - 1)} / 86400)",
            lambda: f"round({self.fl(d - 1)} / 86400)",
            lambda: f"int({self.fl(d - 1)}) // 86400",
            lambda: f"({self.coarse(d - 1)} {r.choice(['+', '-', '*'])} {r.randint(1, 9)})",
            lambda: f"({self.coarse(d - 1)} {r.choice(['%', '//'])} {r.randint(2, 9)})",
            lambda: f"int({self.date(d - 1)}.strftime('%j'))",
            lambda: f"time.localtime().{r.choice(['tm_mon', 'tm_mday', 'tm_hour', 'tm_wday', 'tm_yday'])}",
            lambda: f"time.gmtime({self.fl(0)}).{r.choice(['tm_mon', 'tm_mday', 'tm_hour'])}",
            lambda: f"abs({self.coarse(d - 1)} - {r.randint(1, 40)})",
            lambda: f"{r.choice(['min', 'max'])}({self.coarse(d - 1)}, {self.coarse(d - 1)}, {r.randint(1, 40)})",
            lambda: f"divmod({self.coarse(d - 1)}, {r.randint(2, 9)})[{r.randint(0, 1)}]",
            lambda: f"int(math.copysign(1, {self.coarse(d - 1)} - {r.randint(1, 30)}))",
            lambda: f"({self.td(d - 1)}.seconds // {r.choice([60, 600, 3600])} % 24)",
            lambda: f"divmod(abs(int({self.td(d - 1)}.total_seconds())), {r.choice([3600, 86400])})[0]",
            lambda: f"({self.coarse(d - 1)} * int(math.copysign(1, {self.coarse(0)} - {r.randint(1, 20)})))",
            lambda: f"({self.ndt(d - 1)}.replace(second=0, microsecond=0) + timedelta(days={self.coarse(0)} % 9)).month",
            lambda: f"({self.ndt(d - 1)}.replace(minute=0, second=0, microsecond=0) - timedelta(hours={self.ndt(0)}.hour)).{r.choice(['day', 'hour', 'month'])}",
            lambda: f"{{1: 5, 2: 6, 12: 7, 30: 8}}.get({self.coarse(d - 1)}, {r.choice(['0', self.coarse(0)])})",
            lambda: f"int(Z.utcoffset({self.ndt(d - 1)}).total_seconds() // 3600)",
            lambda: f"sum(1 for k in range(7) if ({self.date(0)} + timedelta(days=k)).weekday() < {r.randint(1, 6)})",
            lambda: f"len({{{self.coarse(d - 1)}, {self.coarse(0)}, {r.randint(1, 12)}}})",
            lambda: f"calendar.monthrange({self.date(0)}.year, {self.date(0)}.month)[1]",
            # through native code, and back
            lambda: f"int(re.sub('x', lambda m: str({self.coarse(d - 1)}), 'x'))",
            lambda: f"len({r.choice(['[0]', chr(39) + 'a' + chr(39), '(1,)'])} * abs({self.coarse(d - 1)} % 7))",
            lambda: f"len(Held({self.coarse(d - 1)}))",
            lambda: f"operator.index(Held({self.coarse(d - 1)}))",
            lambda: f"math.floor(Held({self.coarse(d - 1)}))",
            lambda: f"json.loads(json.dumps([{{'a': {self.coarse(d - 1)}}}]))[0]['a']",
            lambda: f"int(Decimal({self.coarse(d - 1)}) / 3 + {self.coarse(0)})",
            lambda: f"int(Decimal('1.5') * {self.coarse(d - 1)})",
            lambda: f"int(Fraction({self.coarse(d - 1)}, 7) * {self.coarse(0)})",
            lambda: f"int(sum([0.5, {self.coarse(d - 1)}, {self.coarse(0)}]))",
            lambda: f"int(operator.mul(1.5, {self.coarse(d - 1)}))",
            lambda: f"sorted([15.5, {self.coarse(d - 1)}, {self.coarse(0)}, 3])[2]",
            lambda: f"max(10.5, {self.coarse(d - 1)})",
            lambda: f"struct.unpack('q', struct.pack('q', {self.coarse(d - 1)}))[0]",
            lambda: f"sum(bytes({self.coarse(d - 1)} % 9 for _ in range(2)))",
            lambda: f"functools.reduce(operator.add, [0.5, {self.coarse(d - 1)}, {self.coarse(0)}])",
            lambda: f"int(eval('x + 0.5', {{'x': {self.coarse(d - 1)}}}))",
        ])

    def string(self, d: int) -> str:
        r = self.r
        return self.pick(d, [lambda: "date.today().isoformat()",
                             lambda: "datetime.now().strftime('%Y-%m-%d')"], [
            lambda: f"{self.ndt(d - 1)}.strftime({r.choice(['%Y%m%d', '%d/%m/%Y', '%a %b %d', '%H h', '%Y-W%U', '%y%j', '%B %Y', '%-d/%-m', '%e %^b', '%k h %-M', '%-Y.%d'])!r})",
            lambda: f"{self.ndt(d - 1)}.isoformat()[:{r.choice([4, 7, 10, 13])}]",
            lambda: f"str({self.date(d - 1)})",
            lambda: f"f'{{{self.coarse(d - 1)}:03d}}|{{{self.coarse(d - 1)}}}'",
            lambda: f"('%d-%s' % ({self.coarse(d - 1)}, {self.coarse(d - 1)}))",
            lambda: f"'{{:%Y/%m}} {{}}'.format({self.ndt(d - 1)}, {self.coarse(d - 1)})",
            lambda: f"'-'.join([{self.string(d - 1)}, str({self.coarse(d - 1)})])",
            lambda: f"f'{{{self.fl(d - 1)} / 86400:.{r.randint(0, 1)}f}}'",
            lambda: f"('%.0f' % ({self.fl(d - 1)} / 864000))",
            lambda: f"str({self.coarse(d - 1)})",
            lambda: self.string(d - 1) + "." + r.choice(["upper()", "zfill(12)", "replace('-', '')", "split('-')[0]"]),
            lambda: "time.strftime('%d.%m.%Y')",
            # through native code, and back
            lambda: f"json.dumps({{'a': {self.coarse(d - 1)}, 'b': [{self.string(d - 1)}]}})",
            lambda: f"json.dumps([object()], default=lambda o: {self.string(d - 1)})",
            lambda: f"('%s|%r' % (Held({self.string(d - 1)}), Held({self.coarse(d - 1)})))",
            lambda: f"'{{}}/{{!r}}'.format(Held({self.string(d - 1)}), [Held({self.coarse(0)})])",
            lambda: f"re.sub('-', lambda m: {self.string(d - 1)}, 'a-b')",
            lambda: f"str([{self.date(d - 1)}, {self.coarse(d - 1)}, Held({self.coarse(0)})])",
            lambda: f"str(PurePosixPath('/a') / {self.string(d - 1)})",
            lambda: f"hashlib.md5({self.string(d - 1)}.encode()).hexdigest()[:4]",
            lambda: f"'{{a}}'.format_map(Held({self.string(d - 1)}))",
            lambda: f"''.join(map(str, [{self.coarse(d - 1)}, {self.date(0)}]))",
        ])

    def boolean(self, d: int) -> str:
        r = self.r
        op = r.choice(["<", "<=", ">", ">=", "<", ">", "==", "!="])
        return self.pick(d, [lambda: f"({self.ndt(1)} {op} {self.const_dt()}))",
                             lambda: f"({self.date(1)} {op} {self.date(1)})"], [
            lambda: f"({self.adt(d - 1)} {op} {self.const_dt()}, tzinfo=Z))",
            lambda: f"({self.adt(d - 1)} {op} {self.adt(d - 1)})",
            lambda: f"({self.ndt(d - 1)} {op} {self.ndt(d - 1)})",
            lambda: f"({self.td(d - 1)} {op} {self.td(d - 1)})",
            lambda: f"(abs(int(round({self.twice(d)}))) {op} {r.choice([45, 3600, 80000, 86400, 200000])})",
            lambda: f"({self.twice(d)} {op} {r.choice([-86400, 0, 7200])})",
            lambda: f"({self.fl(d - 1)} {op} {self.fl(d - 1)})",
            lambda: f"({self.coarse(d - 1)} {op} {self.coarse(d - 1)})",
            lambda: f"({self.coarse(d - 1)} {op} {r.randint(0, 31)})",
            lambda: f"({r.randint(0, 31)}.5 {op} {self.coarse(d - 1)})",
            lambda: f"(Decimal('{r.randint(0, 31)}.5') {op} {self.coarse(d - 1)})",
            lambda: f"((1.5, {self.coarse(d - 1)}) {op} (1.5, {r.randint(0, 31)}.0))",
            lambda: f"bool(Held({self.coarse(d - 1)} % 3))",
            lambda: f"({self.string(d - 1)} {op} {self.string(d - 1)})",
            lambda: f"({self.coarse(d - 1)} in (1, 3, 5, 12, 26))",
            lambda: f"({self.coarse(d - 1)} in {{0, 2, 4, 7, 11}})",
            lambda: f"('1' in {self.string(d - 1)})",
            lambda: f"({self.date(d - 1)} in {{{self.date(-1)}, date({self.y}, 12, 25), date({self.y + 1}, 1, 1)}})",
            lambda: f"{self.ndt(d - 1)}.time() {r.choice(['<', '>='])} dtime({r.randint(0, 23)}, {r.randint(0, 59)})",
            lambda: f"({self.boolean(d - 1)} {r.choice(['and', 'or'])} {self.boolean(d - 1)})",
            lambda: f"(not {self.boolean(d - 1)})",
        ])

    def program(self) -> str:
        r, d = self.r, self.r.randint(1, 3)
        lines = ["def f():"]
        names = []
        for i in range(r.randint(0, 2)):
            kind = r.choice(["ndt", "date", "coarse", "string"])
            lines.append(f"    v{i} = {getattr(self, kind)(d)}")
            names.append((f"v{i}", kind))
        for _ in range(r.randint(1, 3)):
            cond = self.boolean(d)
            if names and r.random() < .5:
                n, kind = r.choice(names)
                cond = {"ndt": f"{n} > {self.ndt(1)}", "date": f"{n} <= {self.date(1)}",
                        "coarse": f"{n} % 2", "string": f"{n} < {self.string(1)}"}[kind]
            lines.append(f"    if {cond}:")
            lines.append(f"        return ({r.randint(0, 9)}, {r.choice([self.coarse, self.string, self.boolean])(d)})")
        lines.append(f"    return {r.choice([self.coarse, self.string, self.boolean])(d)}")
        return "\n".join(lines) + "\n"


def load(path: str):
    spec = importlib.util.spec_from_file_location("prog_" + os.path.basename(path)[:-3], path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def compute(paths: list[str]) -> None:
    """Role 1: predict (imports ephemerides)."""
    sys.path.insert(0, SRC)
    import ephemerides
    from datetime import datetime, timedelta, timezone
    out = {}
    for path in paths:
        meta = json.load(open(path + ".json"))
        a = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=meta["start"])
        b = a + timedelta(days=meta["days"])
        t0 = time.perf_counter()
        rec: dict = {}
        try:
            tl = ephemerides.timeline(load(path).f, a, b, max_runs=60, max_seconds=5)
            epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
            us = lambda t: (t - epoch) // timedelta(microseconds=1)  # noqa: E731
            rec = {"runs": tl.runs, "complete": tl.complete, "exact": all(p.exact for p in tl),
                   "periods": [[us(p.start), us(p.end), "moving" if p.moving else
                                f"!{type(p.exception).__name__}" if p.exception else repr(p.value)] for p in tl]}
        except ValueError as e:
            if "full resolution" not in str(e):
                raise
            rec = {"volatile": str(e)}
        rec["seconds"] = time.perf_counter() - t0
        out[path] = rec
        if "periods" in rec:
            rec["scanned"] = as_scan(load(path).f, us(a), us(b), path)
        json.dump(out, open(paths[0] + ".pred", "w"))


def as_scan(f, lo: int, hi: int, path: str) -> list:
    """What ``ephemerides scan`` would conclude from a run at a few dates: ``[from, to, result]``."""
    from ephemerides import solver
    from ephemerides.api import execute
    from ephemerides.record import Recorder
    rng, out = random.Random(path), []
    before, solver.LOCAL_BUDGET = solver.LOCAL_BUDGET, 100
    for _ in range(4):
        at = rng.randrange(lo, hi) // 10 ** 6 * 10 ** 6 + rng.choice([0, 0, 123_457])
        ex = execute(f, at=at, frozen=True, lo=lo - at, hi=hi - at)
        if ex.moving or ex.trace.bucket.volatile or ex.trace.incomplete is not None:
            continue
        region, _ = Recorder(lo, hi, at).solve(ex.trace.bucket)
        pairs = region.shift(at).pairs
        value = f"!{type(ex.exception).__name__}" if ex.exception else repr(ex.value)
        out += [[a, b, value] for a, b in (pairs if len(pairs) <= 12 else rng.sample(pairs, 12))]
    solver.LOCAL_BUDGET = before
    return out


def verify(paths: list[str]) -> None:
    """Role 2: replay the untouched program (never imports ephemerides)."""
    import types

    import time_machine

    def quantised() -> float:  # our model of time.time(): whole microseconds
        return (time.time_ns() // 1000) / 1e6
    pred = json.load(open(paths[0] + ".pred"))
    rng = random.Random(7)
    out = {}
    for path in paths:
        rec = pred.get(path)
        if not rec or not rec.get("periods"):
            continue
        mod, ps = load(path), rec["periods"]
        mod.time = types.SimpleNamespace(time=quantised, localtime=lambda: time.localtime(),
                                         gmtime=time.gmtime, strftime=time.strftime)
        f = mod.f
        lo = ps[0][0] if ps else 0
        points = []
        sample = ps if len(ps) <= 60 else rng.sample(ps, 60)
        for a, b, v in sample:
            points += [(a, v), (b - 1, v), ((a + b) // 2, v)]
        for _ in range(40):
            a, b, v = rng.choice(ps)
            points.append((rng.randrange(a, b), v))
        for a, b, v in rec["scanned"]:
            points += [(a, v), (b - 1, v), (rng.randrange(a, b), v)]
        bad = []
        with time_machine.travel(0, tick=False) as traveller:
            for us, want in points:
                if want == "moving":
                    continue
                # A float, because an aware datetime would also move the local
                # time zone.  +0.3 µs keeps it inside the intended microsecond.
                # (Not on whole seconds: there it would hide exact ties, like round(6.5).)
                traveller.move_to((us + 0.3) / 1e6 if us % 1_000_000 else us // 1_000_000)
                try:
                    got = repr(f())
                except Exception as e:  # noqa: BLE001
                    got = f"!{type(e).__name__}"
                if got != want:
                    bad.append([us, want, got])
        out[path] = {"checked": len(points), "bad": bad[:3], "nbad": len(bad), "lo": lo}
    json.dump(out, open(paths[0] + ".ver", "w"))


def valid_program(rng: random.Random, year: int) -> str:
    while True:
        text = Gen(rng, year).program()
        try:
            compile(text, "?", "exec")
            return text
        except SyntaxError:  # nested quotes in f-strings, before Python 3.12
            pass


def batch(seed: int, n: int, folder: str) -> dict:
    rng = random.Random(seed)
    zone, local = rng.choice(ZONES), rng.choice(ZONES)
    paths = []
    for i in range(n):
        year = rng.randint(2025, 2036)
        path = os.path.join(folder, f"p{seed}_{i}.py")
        with open(path, "w") as fh:
            fh.write(HEADER.replace("{zone!r}", repr(zone)) + valid_program(rng, year))
        start = int((year - 1970) * 365.25 * 86400) + rng.randrange(0, 300 * 86400)
        json.dump({"start": start, "days": rng.choice([3, 30, 400, 1500])}, open(path + ".json", "w"))
        paths.append(path)
    env = {**os.environ, "TZ": local, "PYTHONWARNINGS": "ignore", "EPHEMERIDES_NO_CACHE": "1",
           "EPHEMERIDES_STRICT": "1"}
    for role in ("compute", "verify"):
        p = subprocess.run([sys.executable, __file__, "--role", role, *paths], env=env,
                           capture_output=True, text=True, timeout=900)
        if p.returncode:
            return {"seed": seed, "crash": p.stderr[-1500:], "zone": (zone, local)}
    pred, ver = json.load(open(paths[0] + ".pred")), json.load(open(paths[0] + ".ver"))
    return {"seed": seed, "zone": (zone, local), "pred": pred, "ver": ver}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--programs", type=int, default=200)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--seconds", type=float, default=50, help="stop starting new batches after this long")
    ap.add_argument("--slowest", action="store_true")
    ap.add_argument("--role")
    ap.add_argument("paths", nargs="*")
    a = ap.parse_args()
    if a.role:
        return {"compute": compute, "verify": verify}[a.role](a.paths)
    folder = tempfile.mkdtemp(prefix="ephfuzz")
    per = 5
    t0, slow = time.time(), []
    seeds = [a.seed * 100_000 + i for i in range(max(1, a.programs // per))]
    tot = {"programs": 0, "volatile": 0, "periods": 0, "points": 0, "runs": 0, "wrong_programs": 0,
           "wrong_points": 0, "complete": 0, "crashes": 0, "seconds": 0.0}
    shown = 0
    with ThreadPoolExecutor(a.jobs) as ex:
        for res in ex.map(lambda s: batch(s, per, folder) if time.time() - t0 < a.seconds else None, seeds):
            if res is None:
                continue
            if "crash" in res:
                tot["crashes"] += 1
                if shown < 4:
                    shown += 1
                    print("CRASH", res["seed"], res["zone"], res["crash"][-900:])
                continue
            for path, rec in res["pred"].items():
                tot["programs"] += 1
                tot["seconds"] += rec["seconds"]
                slow.append((rec["seconds"], path, rec.get("runs")))
                if rec.get("volatile"):
                    tot["volatile"] += 1
                    print("REFUSED", rec["volatile"][:200])
                    continue
                v = res["ver"].get(path, {"checked": 0, "nbad": 0})
                tot["periods"] += len(rec["periods"])
                tot["points"] += v["checked"]
                tot["runs"] += rec["runs"]
                tot["complete"] += rec["complete"]
                if v["nbad"]:
                    tot["wrong_programs"] += 1
                    tot["wrong_points"] += v["nbad"]
                    if shown < 4:
                        shown += 1
                        print("WRONG", path, res["zone"], v["bad"][:2])
                        print(open(path).read().split("UTC = timezone.utc\n")[1])
    if a.slowest:
        for sec, path, runs in sorted(slow, reverse=True)[:3]:
            print(f"SLOW {sec:.1f}s {runs} runs", open(path + ".json").read())
            print(open(path).read().split("UTC = timezone.utc\n")[1])
    print(json.dumps(tot))


if __name__ == "__main__":
    main()
