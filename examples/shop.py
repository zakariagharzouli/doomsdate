"""A shop in Paris: opening hours, holidays, time zone.  Nothing here mentions a lifetime.

    python examples/shop.py
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import doomsdate

PARIS = ZoneInfo("Europe/Paris")


def easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    e = (32 + 2 * (b % 4) + 2 * (c // 4) - d - c % 4) % 7
    f = d + e - 7 * ((a + 11 * d + 22 * e) // 451) + 114
    return date(year, f // 31, f % 31 + 1)


def state() -> str:
    """What the web site shows."""
    here = datetime.now(PARIS)
    if here.date() == easter(here.year) + timedelta(days=1):
        return "closed (Easter Monday)"
    if (here.month, here.day) in {(1, 1), (5, 1), (12, 25)}:
        return "closed (public holiday)"
    if here.weekday() == 6:
        return "closed (Sunday)"
    closing = 17 if here.weekday() == 5 else 19
    return f"open until {closing}:00" if 9 <= here.hour < closing else "closed"


if __name__ == "__main__":
    r = doomsdate.until(state)
    print("Now:            ", r.value)
    print("Guaranteed until:", r.valid_until.astimezone(PARIS))
    print("Because of:     ", r.cause)

    # The weekend of Easter 2027, when the clocks also change.
    print("\n26 to 31 March 2027:")
    start = datetime(2027, 3, 26, tzinfo=PARIS)
    t = doomsdate.timeline(state, start, start + timedelta(days=5))
    for p in t:
        print(f"    {p.start.astimezone(PARIS):%a %d %H:%M %Z} -> {p.end.astimezone(PARIS):%a %d %H:%M %Z}  {p.value}")
    print(f"    ({len(t)} periods, {t.runs} runs, fully covered: {t.complete})")

    # A cache without a lifetime to choose.
    cached_state = doomsdate.cached(state)
    for _ in range(10_000):
        cached_state()
    print("\n10,000 calls:", cached_state.cache_info())
    assert datetime.now(timezone.utc) < r.valid_until
