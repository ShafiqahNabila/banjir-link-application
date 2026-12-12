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


templates.env.filters["time"] = _time
templates.env.filters["day_time"] = _day_time
