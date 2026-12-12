"""Time helpers. The business operates on India Standard Time (IST, UTC+05:30)."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

BUSINESS_TZ = ZoneInfo("Asia/Kolkata")
UTC_FMT = "%Y-%m-%dT%H:%M:%SZ"


def parse_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime(UTC_FMT)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def business_date(utc_value: str) -> str:
    """The IST calendar date a UTC timestamp belongs to."""
    return parse_utc(utc_value).astimezone(BUSINESS_TZ).date().isoformat()


def utc_range_for_business_date(day: str) -> tuple[str, str]:
    """[start, end) in UTC covering one IST calendar day."""
    d = date.fromisoformat(day)
    start_local = datetime.combine(d, time(0, 0), tzinfo=BUSINESS_TZ)
    end_local = start_local + timedelta(days=1)
    return format_utc(start_local), format_utc(end_local)


def local_time(dt: datetime) -> time:
    return dt.astimezone(BUSINESS_TZ).time()
