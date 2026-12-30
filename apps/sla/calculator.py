from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone


def _parse_hhmm(value: str, fallback: time) -> time:
    try:
        parts = value.strip().split(":")
        return time(int(parts[0]), int(parts[1]))
    except (AttributeError, ValueError, IndexError):
        return fallback


def is_working_day(day: date, working_days: set[int], holidays: set[date]) -> bool:
    return day.weekday() in working_days and day not in holidays


def normalize_to_working_start(
    dt: datetime,
    *,
    working_days: set[int],
    work_start: time,
    work_end: time,
    holidays: set[date],
    tz: ZoneInfo,
) -> datetime:
    """Snap a timestamp onto the next valid instant inside a working window."""
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, tz)
    local_dt = dt.astimezone(tz)

    if not working_days:
        return local_dt

    cur_date = local_dt.date()
    cur_time = local_dt.time()

    for _ in range(3660):
        if is_working_day(cur_date, working_days, holidays):
            if cur_time < work_start:
                return datetime.combine(cur_date, work_start, tzinfo=tz)
            if cur_time < work_end:
                return datetime.combine(cur_date, cur_time, tzinfo=tz)
        cur_date += timedelta(days=1)
        cur_time = work_start

    return local_dt


def add_working_hours(
    start_dt: datetime,
    hours: float,
    *,
    working_days: set[int],
    work_start: time,
    work_end: time,
    holidays: set[date],
    tz: ZoneInfo | None = None,
) -> datetime:
    """Add working hours across valid business intervals, skipping weekends and holidays."""
    tz = tz or ZoneInfo(settings.TIME_ZONE)
    if hours <= 0:
        return normalize_to_working_start(
            start_dt,
            working_days=working_days,
            work_start=work_start,
            work_end=work_end,
            holidays=holidays,
            tz=tz,
        )

    cur = normalize_to_working_start(
        start_dt,
        working_days=working_days,
        work_start=work_start,
        work_end=work_end,
        holidays=holidays,
        tz=tz,
    )
    remaining_seconds = int(round(float(hours) * 3600))

    for _ in range(3660):
        if not is_working_day(cur.date(), working_days, holidays):
            cur = datetime.combine(cur.date() + timedelta(days=1), work_start, tzinfo=tz)
            continue
        shift_end = datetime.combine(cur.date(), work_end, tzinfo=tz)
        available = int((shift_end - cur).total_seconds())
        if available <= 0:
            cur = datetime.combine(cur.date() + timedelta(days=1), work_start, tzinfo=tz)
            continue
        if remaining_seconds <= available:
            return cur + timedelta(seconds=remaining_seconds)
        remaining_seconds -= available
        cur = datetime.combine(cur.date() + timedelta(days=1), work_start, tzinfo=tz)

    return cur


def add_working_days(
    start_dt: datetime,
    days: int,
    *,
    working_days: set[int],
    work_start: time,
    work_end: time,
    holidays: set[date],
    tz: ZoneInfo | None = None,
) -> datetime:
    """Add N full working days (skipping weekends and holidays) from the normalized start."""
    tz = tz or ZoneInfo(settings.TIME_ZONE)
    start_norm = normalize_to_working_start(
        start_dt,
        working_days=working_days,
        work_start=work_start,
        work_end=work_end,
        holidays=holidays,
        tz=tz,
    )
    if days <= 0:
        return start_norm

    shift_hours = (
        datetime.combine(date(2000, 1, 1), work_end) - datetime.combine(date(2000, 1, 1), work_start)
    ).total_seconds() / 3600.0
    return add_working_hours(
        start_norm,
        days * shift_hours,
        working_days=working_days,
        work_start=work_start,
        work_end=work_end,
        holidays=holidays,
        tz=tz,
    )


def working_seconds_between(
    start_dt: datetime,
    end_dt: datetime,
    *,
    working_days: set[int],
    work_start: time,
    work_end: time,
    holidays: set[date],
    tz: ZoneInfo | None = None,
) -> int:
    """Return total working seconds elapsed between start_dt and end_dt."""
    tz = tz or ZoneInfo(settings.TIME_ZONE)
    if end_dt <= start_dt:
        return 0
    s_local = start_dt.astimezone(tz)
    e_local = end_dt.astimezone(tz)
    total = 0
    cur_date = s_local.date()
    end_date = e_local.date()

    while cur_date <= end_date:
        if is_working_day(cur_date, working_days, holidays):
            win_start = datetime.combine(cur_date, work_start, tzinfo=tz)
            win_end = datetime.combine(cur_date, work_end, tzinfo=tz)
            eff_start = max(win_start, s_local)
            eff_end = min(win_end, e_local)
            if eff_end > eff_start:
                total += int((eff_end - eff_start).total_seconds())
        cur_date += timedelta(days=1)

    return total
