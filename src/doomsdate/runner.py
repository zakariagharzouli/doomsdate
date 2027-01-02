"""Shared process isolation, wall-time budget and calendar sampling."""

import calendar
import os
import signal
import subprocess
import time
from datetime import UTC, datetime, timedelta

SECOND = 1_000_000
MINUTE, HOUR, DAY = 60 * SECOND, 3600 * SECOND, 86400 * SECOND
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def when(us: int) -> datetime:
    return (EPOCH + timedelta(microseconds=us)).astimezone()


class Exhausted(RuntimeError):
    pass


class Budget:
    def __init__(self, seconds=None, launches=None):
        self.deadline = time.monotonic() + seconds if seconds is not None else None
        self.limit = launches
        self.used = 0

    def execute(self, command, cwd, env, output, timeout=None, stderr=subprocess.STDOUT):
        if self.limit is not None and self.used >= self.limit:
            raise Exhausted("launch budget exhausted")
        remaining = self.deadline - time.monotonic() if self.deadline is not None else None
        if remaining is not None and remaining <= 0:
            raise Exhausted("time budget exhausted")
        global_limit = remaining is not None and (timeout is None or remaining <= timeout)
        self.used += 1
        with subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdout=output,
            stderr=stderr,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        ) as process:
            try:
                return process.wait(remaining if global_limit else timeout)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                if global_limit:
                    raise Exhausted("time budget exhausted") from None
                return None


def calendar_points(lo: int, hi: int) -> list[int]:
    """Dates that catch programs out, then every day of a year at changing hours."""
    now = when(lo)
    y = now.year + 1
    leap = next(
        (
            z
            for z in range(now.year, y + 9)
            if calendar.isleap(z) and when(lo) < datetime(z, 2, 29, 0, 30).astimezone() < when(hi)
        ),
        None,
    )
    out: list[tuple] = []
    if leap is not None:  # the day before and the day after matter as much as the day itself
        out += [
            (leap, 2, 28, 12),
            (leap, 3, 1, 0, 30),
            (leap, 2, 29, 0, 30),
            (leap, 2, 28, 23, 30),
            (leap, 1, 31, 12),
            (leap, 12, 31, 12),
        ]
    out += [
        (y, 1, 31, 12),
        (y, 1, 30, 12),
        (y, 1, 29, 12),
        (y, 2, 28, 12),
        (y, 3, 1, 0, 30),
        (y, 3, 31, 12),
        (y, 3, 30, 12),
        (y, 12, 31, 12),
        (y, 12, 30, 12),
        (y, 1, 1, 12),
        (y, 1, 2, 12),
        (y, 1, 3, 12),
    ]
    for m in range(1, 13):
        out += [(y, m, calendar.monthrange(y, m)[1], 23, 30), (y, m, 1, 0, 30), (y, m, 15, 12)]
    for month, which in ((3, -1), (10, -1), (3, 1), (11, 0)):  # clocks change in Europe, in America
        sunday = [w[6] for w in calendar.monthcalendar(y, month) if w[6]][which]
        out += [(y, month, sunday, 2, 30), (y, month, sunday, 12)]
    points = []
    for ymd in out:
        points.append(int(datetime(*ymd).astimezone().timestamp()) * SECOND)
    midnight = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()) * SECOND
    points += [midnight + DAY + h * HOUR + 5 * MINUTE for h in (0, 3, 6, 9, 12, 15, 18, 21, 23)]
    points += [midnight + i * DAY + (i * 7 % 24) * HOUR + 10 * MINUTE for i in range(1, 367)]
    return [x for x in dict.fromkeys(points) if lo + MINUTE < x < hi - HOUR]
