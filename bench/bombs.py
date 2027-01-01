"""Random date bombs: how many does ``ephemerides scan`` find, and when does it say they go off?

Each test of a random suite fails when one to three random circumstances meet
("it is a Friday", "it is the 13th", "it is June").  The truth does not come
from the tool: the same circumstances are evaluated hour by hour over ten years,
on ordinary dates.  Two other ways of looking are judged by the same truth: one
run sixteen years later, and as many runs as the tool made, evenly spaced.

    python bench/bombs.py [--suites 5] [--tests 100] [--seed 1]
"""

from __future__ import annotations

import argparse
import calendar
import os
import random
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

START = datetime(2026, 7, 1, 10, tzinfo=timezone.utc)
HOURS = int(10 * 365.2425 * 24)


def circumstance(r: random.Random) -> str:
    y, m, d, h, w = r.randint(2027, 2036), r.randint(1, 12), r.randint(1, 31), r.randint(1, 23), r.randint(0, 6)
    day = date(2026, 7, 2) + timedelta(days=r.randrange(3640))
    return r.choice([
        f"n.month == {m}", f"n.month == {m}", f"n.day == {d}", f"n.day == {d}", f"n.day > {min(d, 30)}",
        f"n.weekday() == {w}", f"n.weekday() >= {max(w, 1)}", f"n.hour < {h}", f"n.hour >= {h}", f"n.hour == {h}",
        f"n.year == {y}", f"n.year >= {y}", f"n.date() >= {day!r}", f"n.date() == {day!r}",
        f"n.date() + timedelta(days={r.choice([7, 30, 90, 365])}) > {day!r}",
        f"time.time() > {int(datetime(day.year, day.month, day.day, h, tzinfo=timezone.utc).timestamp())}",
        f"n.strftime('%j') == '{r.randint(1, 365):03d}'", f"n.strftime('%m-%d') == '{day:%m-%d}'",
        "n.isocalendar()[1] == 53", "calendar.isleap(n.year)", "(n + timedelta(days=1)).day == 1",
        "(n.month, n.day) == (2, 29)", f"(n + timedelta(days={r.randint(1, 60)})).year > n.year",
        f"str(n.date()).endswith('{d:02d}')", f"(n - timedelta(days=n.weekday())).day == {min(d, 28)}",
        f"n.date().toordinal() % {r.choice([7, 30, 100])} == {r.randint(0, 6)}", f"n.date() in HOLIDAYS[{r.randint(0, 2)}:]",
    ]).replace("datetime.date(", "date(")


HEADER = '''import calendar, time
from datetime import date, datetime, timedelta, timezone
HOLIDAYS = [date(2027, 3, 29), date(2029, 5, 21), date(2030, 11, 11), date(2033, 4, 18)]
'''


def suite(r: random.Random, tests: int) -> tuple[str, dict[str, str]]:
    """Tests that pass at ``START``, as source, and the circumstances in which each fails."""
    code, when = [HEADER], {}
    while len(when) < tests:
        parts = [circumstance(r) for _ in range(r.choice([1, 2, 2, 3]))]
        name = f"test_{len(when):03d}"
        if truth(parts, [START])[0]:
            continue
        when[name] = parts
        now = "    n = datetime.now(timezone.utc)\n"
        if r.random() < 0.5:
            code.append(f"def {name}():\n{now}    assert not ({' and '.join(parts)})\n")
        else:
            lines = [f"{'    ' * (i + 1)}if {p}:\n" for i, p in enumerate(parts)]
            code.append(f"def {name}():\n{now}{''.join(lines)}{'    ' * (len(parts) + 1)}raise ValueError(n)\n")
    return "\n".join(code), when


class _Time:
    """``time.time()`` for the truth."""
    now = 0.0

    def time(self) -> float:
        return self.now


def truth(parts: list[str], instants: list[datetime]) -> list[bool]:
    clock = _Time()
    space = {"date": date, "datetime": datetime, "timedelta": timedelta, "calendar": calendar, "time": clock}
    exec(HEADER.partition("\n")[2].partition("\n")[2], space)
    test = eval("lambda n: " + " and ".join(f"({p})" for p in parts), space)
    out = []
    for n in instants:
        clock.now = n.timestamp()
        out.append(bool(test(n)))
    return out


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--suites", type=int, default=5)
    a.add_argument("--tests", type=int, default=100)
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--max-runs", type=int, default=40)
    a.add_argument("--show", action="store_true")
    args = a.parse_args()
    from ephemerides.scan import Scanner, when as instant
    os.environ["TZ"] = "UTC"
    hours = [START + timedelta(hours=h, seconds=30) for h in range(HOURS)]
    total = dict.fromkeys(("bombs", "duds", "found", "dated", "false alarms", "broken promises", "16 years", "regular",
                           "announced as possible"), 0)
    rare: dict[str, list[int]] = {"less than a day a year": [0, 0, 0, 0], "up to a month a year": [0, 0, 0, 0],
                                  "more": [0, 0, 0, 0]}
    for seed in range(args.seed, args.seed + args.suites):
        source, tests = suite(random.Random(seed), args.tests)
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "test_bombs.py"), "w", encoding="utf-8") as f:
                f.write(source)
            s = Scanner([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=d, start=START,
                        max_runs=args.max_runs)
            report = s.scan()
            fate = {c.test.partition("::")[2]: c for c in report.changes if c.confirmed is not False}
            proved = {t.name.partition("::")[2] for t in report.proved + report.blind}
        runs = min(100, sum(s.runs.values()))
        spaced = [START + timedelta(hours=(i + 0.5) * HOURS / runs) for i in range(runs)]
        for name, parts in tests.items():
            bad = truth(parts, hours)
            c = fate.get(name)
            if not any(bad):
                total["duds"] += 1
                total["false alarms"] += c is not None
                continue
            first, share = hours[bad.index(True)], sum(bad) / HOURS
            later = truth(parts, [START + timedelta(days=16 * 365.2425)])[0]
            regular = any(truth(parts, spaced))
            dated = c is not None and abs(instant(c.at) - first) < timedelta(hours=1, minutes=1)
            total["bombs"] += 1
            total["found"] += c is not None
            total["dated"] += dated
            total["16 years"] += later
            total["regular"] += regular
            total["broken promises"] += name in proved and not dated
            total["announced as possible"] += c is None and name not in proved
            row = rare["less than a day a year" if share < 1 / 365 else "up to a month a year" if share < 1 / 12 else "more"]
            for i, v in enumerate((1, c is not None, later, regular)):
                row[i] += v
            if args.show and not dated:
                print(f"  {name} {' and '.join(parts)}: first {first:%Y-%m-%d %H:%M}, {share:.3%} of the time, "
                      f"{'said ' + str(instant(c.at)) if c else 'not found'}"
                      f"{', PROMISED OTHERWISE' if name in proved else ''}")
        print(f"suite {seed}: {s.runs['observe']} observed and {s.runs['plain']} untouched runs, {s.seconds:.0f} s", flush=True)
    print()
    print(f"{total['bombs']} tests will fail within ten years, {total['duds']} will not")
    print(f"  ephemerides     {total['found']:4d} found, {total['dated']} with the right first hour, "
          f"{total['false alarms']} false alarms")
    print(f"                  {total['announced as possible']} not found, but reported as not fully accounted for; "
          f"{total['broken promises']} wrongly said to be accounted for")
    print(f"  16 years later  {total['16 years']:4d} found (one run, no date)")
    print(f"  evenly spaced   {total['regular']:4d} found (up to 100 runs, no date)")
    print()
    print(f"{'the test fails':26s}{'tests':>7s}{'ephemerides':>13s}{'16 years':>10s}{'spaced':>8s}")
    for name, (n, mine, later, regular) in rare.items():
        print(f"{name:26s}{n:7d}{mine:13d}{later:10d}{regular:8d}")


if __name__ == "__main__":
    main()
