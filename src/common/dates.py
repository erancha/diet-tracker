"""Calendar arithmetic pinned to Asia/Jerusalem — the "day" a submission belongs to is the
user's local day, regardless of the Lambda's UTC clock."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Jerusalem")


def today() -> str:
    return datetime.now(TZ).date().isoformat()


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def clock_time() -> str:
    """Wall-clock "HH:MM" — the time-of-day half of a moment whose date is already known from the
    key it is stored under."""
    return datetime.now(TZ).strftime("%H:%M")


def days_before(day: str, n: int) -> str:
    return (date.fromisoformat(day) - timedelta(days=n)).isoformat()


def weekday_index(day: str) -> int:
    """The date's weekday counted Sunday-first, the way appconfig.WEEKDAYS, the schedules and the
    frontend all index a week; isoweekday() counts Monday as 1 and Sunday as 7."""
    return date.fromisoformat(day).isoweekday() % 7


def closing_day(until: str) -> str:
    """The day still open to closing: yesterday while the clock sits before the small-hours
    "HH:MM" bound the day-close config sets, today from then on."""
    day = today()
    return days_before(day, 1) if clock_time() < until else day


def meal_day(at: str, until: str) -> str:
    """The day record a meal belongs to. An eating day stretches past midnight, so a meal timed
    before the small-hours "HH:MM" bound the day-close config sets belongs to the day that ran
    into it rather than to the calendar date it reads."""
    moment = datetime.fromisoformat(at)
    return (moment.date() - timedelta(days=1) if moment.strftime("%H:%M") < until
            else moment.date()).isoformat()


def elapsed_in_day(day, at) -> str:
    """The "HH:MM:SS" a timed entry of a day (a meal, a recorded amount of water) is keyed
    under: hours elapsed from that day's own midnight, so sort-key order stays chronological. A
    day stretches into the small hours of the next date, and an entry timed there keys past the
    twenty-fourth hour rather than back at zero."""
    elapsed = (datetime.fromisoformat(at).replace(tzinfo=None)
               - datetime.combine(date.fromisoformat(day), time.min))
    hours, rest = divmod(int(elapsed.total_seconds()), 3600)
    return f"{hours:02d}:{rest // 60:02d}:{rest % 60:02d}"
