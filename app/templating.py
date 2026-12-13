"""Shared Jinja templates object and display helpers."""
import os

from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "templates"))


def _time(dt):
    """9:05 PM (works on Windows, Mac and Linux)."""
    return dt.strftime("%I:%M %p").lstrip("0") if dt else ""


def _day_time(dt):
    """12 Dec, 9:05 PM"""
    return f"{dt.day} {dt.strftime('%b')}, {_time(dt)}" if dt else ""


def _myt(value):
    """Supabase timestamp (UTC text) -> '13 Dec, 5:12 PM' in Malaysia time."""
    from datetime import datetime, timedelta, timezone
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return _day_time(dt.astimezone(timezone(timedelta(hours=8))))


templates.env.filters["time"] = _time
templates.env.filters["myt"] = _myt
templates.env.filters["day_time"] = _day_time
