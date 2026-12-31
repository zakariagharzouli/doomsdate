"""Functions on packages that were never used while ephemerides was written."""

import http.cookiejar
from datetime import date, datetime, timezone

import astral
import astral.sun
import django
from django.conf import settings
settings.configure(USE_TZ=True, TIME_ZONE="Europe/Paris", SECRET_KEY="x" * 40, USE_I18N=False, INSTALLED_APPS=["django.contrib.humanize"],
                   TEMPLATES=[{"BACKEND": "django.template.backends.django.DjangoTemplates"}])
django.setup()
from django.core import signing
from django.template import engines
from django.utils import dateformat, timesince, timezone as djtz
from django.contrib.humanize.templatetags import humanize as djh
import isodate
import pendulum
import timeago
import whenever
import workalendar.europe

UTC = timezone.utc
FR = workalendar.europe.France()
PARIS = astral.LocationInfo("Paris", "France", "Europe/Paris", 48.8566, 2.3522)


class _Fixed(signing.TimestampSigner):
    def timestamp(self):
        return signing.b62_encode(1798700000)


SIGNED = _Fixed(salt="s").sign("bonjour")
EVENT = datetime(2027, 9, 1, 8, tzinfo=UTC)
TEMPLATE = engines["django"].from_string("{% load humanize %}{% now 'j F Y' %} {{ d|date:'D d M' }} {{ d|naturalday }}")


def django_timesince():
    return timesince.timesince(datetime(2025, 3, 1, tzinfo=UTC), depth=1)


def django_timeuntil():
    return timesince.timeuntil(EVENT, depth=1)


def django_naturalday():
    return djh.naturalday(date(2027, 4, 5))


def django_localdate():
    return dateformat.format(djtz.localtime(), "l j F Y")


def django_template():
    return TEMPLATE.render({"d": date(2027, 2, 3)})


def pendulum_in_paris():
    return pendulum.now("Europe/Paris").start_of("week").to_date_string()


def pendulum_next_monday():
    return pendulum.now("UTC").next(pendulum.MONDAY).to_date_string()


def pendulum_age():
    return pendulum.date(2000, 2, 29).diff(pendulum.today("UTC").date()).in_years()


def astral_is_day():
    now = datetime.now(UTC)
    s = astral.sun.sun(PARIS.observer, date=now.date())
    return s["sunrise"] <= now <= s["sunset"]


def workalendar_next():
    return FR.add_working_days(date.today(), 3).isoformat()


def workalendar_is():
    return FR.is_working_day(date.today())


def isodate_expired():
    return isodate.parse_datetime("2027-05-01T00:00:00Z") + isodate.parse_duration("P1M") < datetime.now(UTC)


def timeago_months():
    return timeago.format(datetime(2025, 1, 1), datetime.now()).split()[1:]


def whenever_today():
    return str(whenever.Instant.now().to_tz("Europe/Paris").date())


def cookie_expiry():
    c = http.cookiejar.Cookie(0, "a", "b", None, False, "x.fr", True, False, "/", True, False,
                              1_830_000_000, False, None, None, {})
    return c.is_expired()


def signed_age():
    try:
        return signing.TimestampSigner(salt="s").unsign(SIGNED, max_age=86400 * 100)
    except signing.SignatureExpired:
        return "expired"
