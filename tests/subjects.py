"""Ordinary code, written without any thought for ephemerides.

Every function takes no argument, or only simple ones; ``test_timeline.py``
computes its whole future and compares it with real executions.
"""

from __future__ import annotations

import calendar
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from datetime import time as clock_time
from email.utils import formatdate, parsedate_to_datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

PARIS, NEW_YORK = ZoneInfo("Europe/Paris"), ZoneInfo("America/New_York")
UTC = timezone.utc


def shop_is_open():
    now = datetime.now(PARIS)
    if now.date() in {date(now.year, 5, 1), date(now.year, 12, 25), date(now.year, 1, 1)}:
        return False
    return now.weekday() < 5 and clock_time(9) <= now.time() < clock_time(18, 30)


def age(born=date(2000, 2, 29)):
    today = date.today()
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def same_day_next_year():
    today = date.today()
    return today.replace(year=today.year + 1)


def last_day_of_month():
    now = datetime.now()
    return calendar.monthrange(now.year, now.month)[1]


def quarter_label():
    t = date.today()
    return f"{t.year}-Q{(t.month - 1) // 3 + 1}"


def token_expired():
    return int(time.time()) > 1_830_297_600


def price():
    now = datetime.now(UTC)
    if datetime(2028, 11, 24, tzinfo=UTC) <= now < datetime(2028, 11, 28, tzinfo=UTC):
        return 79
    return 99 if now.hour >= 6 else 89


def next_meeting():
    """Every other Tuesday at 10:00 in New York."""
    first = datetime(2027, 1, 5, 10, tzinfo=NEW_YORK)
    now = datetime.now(NEW_YORK)
    while first <= now:
        first += timedelta(days=14)
    return first.isoformat()


def days_left():
    return (date(2030, 1, 1) - date.today()).days


def log_name():
    return "app-%s.log" % time.strftime("%Y%m")


def http_date_round_trip():
    return parsedate_to_datetime(formatdate(1_900_000_000, usegmt=True)) < datetime.now(UTC)


def parses_its_own_format():
    text = datetime.now().strftime("%d %b %Y")
    return datetime.strptime(text, "%d %b %Y").date().isoformat()


def regex_on_date():
    m = re.match(r"(\d+)-(\d+)", date.today().isoformat())
    return int(m[2]) in (6, 7, 8)


def json_payload():
    return json.dumps({"year": datetime.now().year, "leap": calendar.isleap(date.today().year)})


@lru_cache(maxsize=None)
def _season(month):
    return ["winter", "spring", "summer", "autumn"][month % 12 // 3]


def season():
    return _season(date.today().month)


def dst_in_paris():
    return bool(datetime.now(PARIS).dst())


def expired_certificate():
    not_after = datetime.strptime("Jun  1 12:00:00 2029 GMT", "%b %d %H:%M:%S %Y %Z")
    return datetime.fromtimestamp(time.time(), UTC).replace(tzinfo=None) > not_after


def week_parity():
    return date.today().isocalendar()[1] % 2 == 0


def try_and_fallback():
    today = date.today()
    try:
        return date(today.year, today.month + 1, today.day).isoformat()
    except ValueError:
        return "clamped"


def elapsed_is_free_of_the_date():
    start = time.time()
    return (time.time() - start) < 5 and datetime.now() - datetime.now() < timedelta(seconds=5)


def struct_fields():
    t = time.gmtime()
    return (t.tm_yday > 100, t.tm_mon, t[6] in (5, 6))


def match_statement():
    match datetime.now().month:
        case 12 | 1 | 2:
            return "cold"
        case m if m > 6:
            return "warm"
    return "mild"


def sorted_deadlines():
    now = datetime.now()
    deadlines = [datetime(2029, 3, 1), datetime(2028, 1, 1), now, datetime(2031, 6, 6)]
    return sorted(deadlines).index(now)


def rate_limit_window():
    return int(time.time() // 3600) % 24


HOLIDAYS = {date(y, m, d) for y in range(2027, 2033) for m, d in ((1, 1), (7, 14), (12, 25))}


def closed_today():
    return date.today() in HOLIDAYS


def unbound_methods():
    return list(map(str.upper, [date.today().strftime("%b")]))[0] + str.lower(time.strftime("%p"))


def through_partial():
    from functools import partial
    return partial(int, base=10)(time.strftime("%m")) % 5


def csv_line():
    import csv
    import io
    out = io.StringIO()
    csv.writer(out).writerow([date.today().year, "x"])
    return out.getvalue()


def split_date():
    y, m, d = str(date.today()).split("-")
    return int(y) % 4 == 0 and m == "02"


def words():
    """The number of pieces depends on the date."""
    return len(date.today().strftime("%d%m%y").split("0"))


def keyword_arguments():
    t = time.time()
    return int(time.strftime("%j"), base=10) // 100, round(t / 86400 / 365.25, ndigits=1), str(object=5)


def sorted_by_native_key():
    names = [date.today().strftime("%B"), "alpha", "July", "Zulu"]
    return sorted(names, key=str.lower)[1]


def dictionary_lookup():
    rates = {2027: 0.2, 2028: 0.21, 2030: 0.25}
    return rates.get(date.today().year, 0.3), date.today().month in rates


def decimal_and_fraction():
    from decimal import Decimal
    return Decimal(date.today().month) / 4 > 2


def sums():
    d = date.today()
    return sum([d.year, d.month]) % 7, max(d.month, 6), min([d.day, 15]), divmod(d.year, 4)


def class_with_state():
    class Lease:
        def __init__(self, days):
            self.end = datetime(2027, 3, 1) + timedelta(days=days)

        @property
        def live(self):
            return datetime.now() < self.end

        def __bool__(self):
            return self.live
    return [bool(Lease(d)) for d in (0, 400, 900)]


def pieces_of_text():
    year, month, day = date.today().isoformat().split("-")
    return int(year) % 4, month.lstrip("0"), day in ("01", "31")


def distance_in_text():
    """Numbers turned into text are not ordered like numbers."""
    days = (date.today() - date(2028, 3, 1)).days
    return f"{days / 30:.0f}" < "3", "%d" % (days // 50) > "2", abs(days) // 100, -days % 7 == 0


def next_quarter_hour():
    now = datetime.now().replace(second=0, microsecond=0)
    at = now + timedelta(minutes=15 - now.minute % 15)
    return at.hour * 60 + at.minute if now.month == 3 and now.day > 25 and now.hour < 5 else at.day


def generator_of_years():
    y = date.today().year
    return [x for x in range(y - 2, y + 3) if calendar.isleap(x)]


def repeated_hour():
    """One hour of each autumn happens twice."""
    here, there = datetime.now(PARIS), datetime.now(UTC)
    return here.fold, here == there, abs(here.timestamp() - time.time()) < 0.001, here.replace(tzinfo=None).fold


def local_repeated_hour():
    now = datetime.now()
    return now.fold, abs(now.timestamp() - time.time()) < 0.001, now.astimezone(NEW_YORK).hour // 12


def naive_paris_as_local():
    return round(datetime.now(PARIS).replace(tzinfo=None).timestamp() - time.time()) // 1800


def missing_hour():
    today = datetime.now(PARIS)
    at = today.replace(hour=2, minute=30, second=0, microsecond=0)
    return at.astimezone(UTC).hour, at == at.astimezone(UTC)


def struct_put_together_again():
    now = datetime(*time.localtime()[:6])
    noon_of_june_30 = now.replace(month=6, day=30, hour=12, minute=0, second=0)
    return now < noon_of_june_30, (now - timedelta(days=7)).timetuple().tm_hour // 12


def fields_that_never_move():
    today = date.today()
    closing = datetime.combine(today, clock_time(22, 0))
    again = datetime(today.year, today.month, today.day, closing.hour, closing.minute)
    now = datetime.now()
    fixed = datetime(2014, 1, 1, now.hour, now.minute, now.second)
    return again + timedelta(days=1) < datetime(2028, 3, 1), closing.time(), fixed.weekday(), fixed.isocalendar()[1]


def one_year_later_at_the_same_hour():
    now = datetime.now()
    then = now + (now.replace(year=now.year + 1, day=min(now.day, 28)) - now)
    return then.hour == 12, then.month, (now + timedelta(days=11 - now.weekday())).hour // 6


def how_long_ago():
    now = datetime.now(ZoneInfo("UTC"))
    same = now.replace(year=now.year + 0, month=now.month, day=min(31, now.day))
    midnight = datetime(*(same + timedelta(days=1, hours=23)).date().timetuple()[:3], tzinfo=now.tzinfo)
    seconds = abs(int(round((now - midnight).total_seconds())))
    for limit, words in ((45, "just now"), (5400, "an hour"), (79200, "hours"), (86400, "23 hours"), (172800, "a day")):
        if seconds < limit:
            return words
    return "days", now.date() < (now.astimezone(PARIS) + timedelta(hours=20)).date()


def shop_closes_late():
    now = datetime.now(PARIS)
    closing = datetime.combine(now.date(), clock_time(22, 0), tzinfo=PARIS)
    reopening = datetime.combine(now.date(), clock_time(6, 0), PARIS) + timedelta(days=1)
    return now < closing, (reopening - now).total_seconds() > 9 * 3600, closing.date() == now.date()
