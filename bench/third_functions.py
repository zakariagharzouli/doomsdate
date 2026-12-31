"""A third set of packages, most of them met by ephemerides for the first time once the second set was dealt with."""

import io
import logging
import tempfile
import zipfile
from datetime import date, datetime, timedelta, timezone

import cachetools
import convertdate
import cronsim
import dateparser
import delorean
import ephem
import feedgen.feed
import fiscalyear
import hijridate
import icalendar
import itsdangerous
import jdatetime
import jinja2
import lunardate
import marshmallow
import moment
import parsedatetime
import persiantools.jdatetime
import pycron
import pytz
import recurring_ical_events
import schedule
import suntime
import tempora
import tenacity
from apscheduler.triggers.cron import CronTrigger
from authlib.jose import jwt
from celery.schedules import crontab

UTC = timezone.utc
PARIS = pytz.timezone("Europe/Paris")
CALENDAR = icalendar.Calendar.from_ical("""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//x//y//FR
BEGIN:VEVENT
UID:1
SUMMARY:Marche
DTSTART;TZID=Europe/Paris:20260106T080000
DTEND;TZID=Europe/Paris:20260106T130000
RRULE:FREQ=WEEKLY;BYDAY=TU,SA
END:VEVENT
END:VCALENDAR
""".replace("\n", "\r\n"))
PAGE = jinja2.Environment().from_string(
    "{% if now.month == 12 %}Joyeux Noel{% else %}Bonjour{% endif %} {{ now.strftime('%d/%m/%Y') }} {{ '%02d'|format(now.day) }}")
CLAIMS = jwt.decode(jwt.encode({"alg": "HS256"}, {"exp": 1830000000, "nbf": 1700000000}, "k" * 32), "k" * 32)


def apscheduler_next():
    return CronTrigger.from_crontab("30 8 * * mon-fri", timezone=PARIS).get_next_fire_time(None, datetime.now(UTC)).isoformat()


def celery_is_due():
    return crontab(minute=0, hour=6, day_of_week="sun").remaining_estimate(datetime(2026, 12, 27, 6, tzinfo=UTC)) < timedelta(0)


def cronsim_next():
    return next(cronsim.CronSim("0 9 1 * *", datetime.now(UTC))).isoformat()


def pycron_is_now():
    return pycron.is_now("0 9-17 * * 1-5", datetime.now(PARIS).replace(minute=0))


def jalali_today():
    return jdatetime.date.today().strftime("%Y/%m/%d")


def persian_today():
    return persiantools.jdatetime.JalaliDate.today().strftime("%A %d %B %Y")


def hijri_today():
    return hijridate.Gregorian.fromdate(date.today()).to_hijri().isoformat()


def hebrew_today():
    d = date.today()
    return convertdate.hebrew.from_gregorian(d.year, d.month, d.day)


def lunar_today():
    d = date.today()
    return str(lunardate.LunarDate.fromSolarDate(d.year, d.month, d.day))


def fiscal_quarter():
    with fiscalyear.fiscal_calendar(start_month=4, start_day=1):
        return str(fiscalyear.FiscalQuarter.current())


def market_open():
    now = datetime.now(PARIS)
    events = recurring_ical_events.of(CALENDAR).between(now, now + timedelta(seconds=1))
    return [str(e["SUMMARY"]) for e in events]


def next_market():
    now = datetime.now(PARIS)
    return str(next(recurring_ical_events.of(CALENDAR).after(now))["DTSTART"].dt)


def jinja_page():
    return PAGE.render(now=datetime.now(PARIS))


def marshmallow_dump():
    class S(marshmallow.Schema):
        day = marshmallow.fields.Date()
        month = marshmallow.fields.DateTime(format="%Y-%m")
    return S().dump({"day": datetime.now(UTC).date(), "month": datetime.now(UTC)})


def pytz_paris():
    return PARIS.normalize(pytz.utc.localize(datetime.utcnow())).strftime("%H h, %d/%m %Z")


def delorean_midnight():
    return str(delorean.Delorean().shift("Europe/Paris").midnight)


def dateparser_yesterday():
    return dateparser.parse("yesterday", languages=["en"]).strftime("%Y-%m-%d")


def parsedatetime_tomorrow():
    return parsedatetime.Calendar().parseDT("tomorrow")[0].strftime("%Y-%m-%d")


def signature_expired():
    s = itsdangerous.TimestampSigner("k")
    s.get_timestamp = lambda: 1798700000
    signed = s.sign("x")
    try:
        return itsdangerous.TimestampSigner("k").unsign(signed, max_age=86400 * 90)
    except itsdangerous.SignatureExpired:
        return "expired"


def authlib_valid():
    try:
        CLAIMS.validate()
        return "valid"
    except Exception as e:
        return type(e).__name__


def schedule_next_run():
    s = schedule.Scheduler()
    return str(s.every().monday.at("07:15").do(print).next_run)


def ttl_cache():
    c = cachetools.TTLCache(10, ttl=60)
    c["today"] = date.today().isoformat()
    return c.get("today")


def feed():
    f = feedgen.feed.FeedGenerator()
    f.id("x"), f.title("t"), f.link(href="http://x"), f.description("d")
    f.lastBuildDate(datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0))
    return f.rss_str()


def moment_month():
    return moment.now().replace(hours=0, minutes=0, seconds=0).format("YYYY-MM")


def tempora_age():
    return tempora.date_range(date(2026, 1, 1), date.today(), timedelta(days=200)).__next__().isoformat(), \
        tempora.gregorian_date(date.today().year, 60).isoformat()


def ephem_phase():
    return str(ephem.next_full_moon(datetime.now(UTC).date().replace(day=1)))


def sunrise():
    return suntime.Sun(48.85, 2.35).get_sunrise_time(datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)).isoformat()


def retried():
    @tenacity.retry(stop=tenacity.stop_after_attempt(2))
    def f():
        return date.today().isocalendar()[1]
    return f()


def zipped():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("a.txt", f"{date.today():%Y}")
    return zipfile.ZipFile(b).read("a.txt")


def logged():
    out = io.StringIO()
    h = logging.StreamHandler(out)
    h.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d"))
    log = logging.Logger("x")
    log.addHandler(h)
    log.warning("week %d", date.today().isocalendar()[1])
    return out.getvalue()


def file_written():
    with tempfile.TemporaryFile("w+") as f:
        print(date.today(), date.today().weekday() < 5, file=f)
        f.seek(0)
        return f.read()
