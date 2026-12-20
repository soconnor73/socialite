import datetime
from zoneinfo import ZoneInfo

# Every venue we scrape is in Minnesota / western Wisconsin.
VENUE_TZ = ZoneInfo('America/Chicago')


def local_datetime_from_ms(ms) -> datetime.datetime:
    """
    Convert a Unix timestamp in milliseconds (as Squarespace's JSON uses) to
    a datetime in the venues' local time zone.

    Never use datetime.fromtimestamp(x) without a tz here: it converts to the
    *machine's* zone, and the Docker container runs in UTC, so a 7:00 PM
    Central event would be dated the following day.
    """
    return datetime.datetime.fromtimestamp(ms / 1000.0, VENUE_TZ)


def infer_year(month: int, day: int, today: datetime.date = None,
               grace_days: int = 60):
    """
    Pick the year for a listing that shows only a month and day ("Jan 14").

    Returns the date in the earliest of last/this/next year that is no more
    than ``grace_days`` in the past, so in December "Jan 14" means next
    January, while a run that has only just ticked over into January still
    reads "Dec 30" as the show from a few days ago. Returns None for
    impossible dates (e.g. Feb 30, or Feb 29 in a non-leap year).
    """
    today = today or datetime.date.today()
    cutoff = today - datetime.timedelta(days=grace_days)
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            candidate = datetime.date(year, month, day)
        except ValueError:
            continue
        if candidate >= cutoff:
            return candidate
    return None
