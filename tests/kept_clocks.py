"""Run by ``test_api.py``: clocks taken before ``ephemerides`` arrives, or asked behind its back.

Prints, for each function, whether its result is announced to hold until the
next midnight, for now only, or for ever (which is always wrong here).
"""

import collections
import dataclasses
import functools
import os
import sqlite3
import subprocess
import time
import warnings
from datetime import date, datetime, timedelta, timezone

try:
    import numpy
    import pandas
    import pydantic
except ImportError:
    numpy = pandas = pydantic = None

assert os.environ["TZ"] == "UTC"
time.tzset()
until_midnight, only_now = [], []
TABLE = {"time": time.time, "today": date.today, "utc": functools.partial(datetime.now, timezone.utc),
         "local": time.localtime}
FIRST = collections.defaultdict(date.today)


class Kept:
    clock = staticmethod(time.time)
    kind = datetime

    def __init__(self):
        self.now = datetime.now


KEPT = Kept()


@dataclasses.dataclass
class Row:
    at: datetime = dataclasses.field(default_factory=datetime.now)
    t: float = dataclasses.field(default_factory=time.time)


class MyDate(date):
    pass


class MyDateTime(datetime):
    pass


def closure():
    now = time.time
    return lambda: now() // 86400


def table_first():
    FIRST.clear()
    return FIRST["x"]


def default_argument(now=time.time):
    return now() // 86400


def default_method(today=date.today):
    return today().day


until_midnight += [
    default_argument, default_method, closure(), table_first,
    lambda: Kept.clock() // 86400, lambda: Kept.kind.now().day, lambda: KEPT.now().day,
    lambda: Row().at.day, lambda: Row().t // 86400, lambda: MyDate.today().day,
    lambda: TABLE["time"]() // 86400, lambda: TABLE["today"]().day, lambda: TABLE["utc"]().day,
    lambda: TABLE["local"]().tm_mday, lambda: [f() for f in map(lambda f: f, [TABLE["today"]])][0].day,
]


def sql(text, *values):
    return lambda: sqlite3.connect(":memory:").execute(text, values).fetchone()[0]


only_now += [
    lambda: MyDateTime.now().day, lambda: MyDateTime.utcnow().day,
    sql("select date('now')"), sql("select CURRENT_DATE"), sql("select date(?)", "now"), sql("select date()"),
    lambda: subprocess.run(["date", "+%d"], capture_output=True).stdout, lambda: os.popen("date +%d").read(),
]
if numpy:
    class Model(pydantic.BaseModel):
        at: datetime = pydantic.Field(default_factory=datetime.now)

    class Derived(Model):
        more: int = 0

    until_midnight += [lambda: pandas.Timestamp(date.today()).day]
    only_now += [
        lambda: Model().at.day, lambda: Derived().at.day,
        lambda: pandas.Timestamp.now().day, lambda: pandas.Timestamp.today().day,
        lambda: pandas.to_datetime("now").day, lambda: str(numpy.datetime64("today")),
        lambda: str(numpy.datetime64("now", "D")),
    ]

from ephemerides import until  # noqa: E402  the subject: everything above came first

warnings.simplefilter("ignore")
midnight = datetime.combine(date.today() + timedelta(days=1), datetime.min.time(), timezone.utc)
for wanted, functions in (("midnight", until_midnight), ("now", only_now)):
    for f in functions:
        r = until(f)
        got = ("for ever" if r.valid_until is None else "now" if r.valid_until == r.computed_at
               else "midnight" if abs(r.valid_until - midnight) < timedelta(milliseconds=1) else str(r.valid_until))
        if got != wanted or r.exception:
            print(f"line {f.__code__.co_firstlineno}: {got}, not {wanted} {r.cause} {r.exception!r}")
print("done")
