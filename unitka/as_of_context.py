"""Date-cutoff helpers: pure functions, no I/O."""
from datetime import date, timedelta
import calendar


def parse_day(value):
    if not isinstance(value, str):
        raise ValueError("Expected an ISO date string YYYY-MM-DD")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Expected a canonical ISO date YYYY-MM-DD")
    return parsed


def resolve_as_of(as_of, today=None):
    """Validate a cutoff. historical=True means strictly before today; future dates are rejected."""
    d = parse_day(as_of)
    t = parse_day(today) if isinstance(today, str) else (today or date.today())
    if d > t:
        raise ValueError("as_of is in the future")
    return {"as_of": as_of, "today": t.isoformat(), "historical": d < t,
            "next_day": (d + timedelta(days=1)).isoformat()}


def cap_range(rng, as_of):
    """Half-open [start, end) range capped so the inclusive as_of day is the last one."""
    nxt = (parse_day(as_of) + timedelta(days=1)).isoformat()
    return rng[0], min(rng[1], nxt)


def last_day_of_month(year, month):
    return date(year, month, calendar.monthrange(year, month)[1])
