"""Everyday functions built on unmodified third-party packages."""

from datetime import date, datetime, timedelta, timezone

import arrow
import babel.dates
import croniter
import dateutil.relativedelta
import dateutil.rrule
import holidays
import humanize
import jwt

UTC = timezone.utc
FRANCE = holidays.country_holidays("FR", years=range(2026, 2034))
TOKEN = jwt.encode({"sub": "42", "exp": datetime(2028, 9, 1, 12, tzinfo=UTC),
                    "nbf": datetime(2027, 3, 1, tzinfo=UTC)}, "k" * 32, algorithm="HS256")


def holidays_working_day():
    today = date.today()
    return today.weekday() < 5 and today not in FRANCE


def holidays_name_of_the_day():
    return FRANCE.get(date.today())


def croniter_next_run():
    return croniter.croniter("30 6 1,15 * *", datetime.now()).get_next(datetime).isoformat()


def croniter_match_day():
    return croniter.croniter.match("* * 29 2 *", datetime.now())


def humanize_natural_day():
    return humanize.naturalday(date(2027, 7, 14))


def humanize_natural_date():
    return humanize.naturaldate(date(2028, 3, 1))


def humanize_age():
    return humanize.naturaldelta(datetime.now() - datetime(2020, 5, 17), months=False)


def arrow_humanize():
    return arrow.get("2028-01-01T00:00:00+00:00").humanize()


def arrow_floor():
    return arrow.utcnow().floor("quarter").isoformat()


def arrow_in_paris():
    return arrow.now("Europe/Paris").format("YYYY-MM-DD ZZ")


def babel_date():
    return babel.dates.format_date(date.today(), "EEE d MMM", locale="fr")


def dateutil_age():
    return dateutil.relativedelta.relativedelta(date.today(), date(2000, 2, 29)).years


def dateutil_next_first_monday():
    rule = dateutil.rrule.rrule(dateutil.rrule.MONTHLY, byweekday=dateutil.rrule.MO(1),
                                dtstart=datetime(2026, 1, 1))
    return rule.after(datetime.now()).date().isoformat()


def dateutil_renewal():
    start = date(2024, 1, 31)
    n = 0
    while start + dateutil.relativedelta.relativedelta(months=n) <= date.today():
        n += 1
    return (start + dateutil.relativedelta.relativedelta(months=n)).isoformat()


def jwt_state():
    try:
        return jwt.decode(TOKEN, "k" * 32, algorithms=["HS256"])["sub"]
    except jwt.PyJWTError as e:
        return type(e).__name__


def jwt_almost_expired():
    claims = jwt.decode(TOKEN, "k" * 32, algorithms=["HS256"], options={"verify_exp": False, "verify_nbf": False})
    return datetime.fromtimestamp(claims["exp"], UTC) - datetime.now(UTC) < timedelta(days=30)
