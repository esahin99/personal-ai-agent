"""Sample data for the public demo, dated relative to today so it always looks current."""

from __future__ import annotations

from datetime import datetime, timedelta


def _next(now: datetime, weekday: int, hour: int, minute: int = 0) -> datetime:
    """The next given weekday (0 = Monday) at a time, strictly after today."""
    days = (weekday - now.weekday()) % 7 or 7
    return (now + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)


def demo_world(now: datetime) -> dict:
    interview = _next(now, 3, 11)  # Thursday 11:00
    fmt = "%Y-%m-%dT%H:%M"
    return {
        "events": [
            {"title": "German course", "start": _next(now, 0, 18).strftime(fmt),
             "duration_minutes": 90, "location": "Volkshochschule Mitte"},
            {"title": "German course", "start": _next(now, 2, 18).strftime(fmt),
             "duration_minutes": 90, "location": "Volkshochschule Mitte"},
            {"title": "Interview with the ML team", "start": interview.strftime(fmt),
             "duration_minutes": 60, "location": "Video call"},
            {"title": "Gym", "start": _next(now, 1, 7, 30).strftime(fmt),
             "duration_minutes": 60},
        ],
        "tasks": [
            {"title": "Prepare slides for the ML interview",
             "due": (interview - timedelta(days=1)).date().isoformat(), "priority": "high"},
            {"title": "Book Anmeldung appointment at the Bürgeramt",
             "due": (now + timedelta(days=5)).date().isoformat()},
            {"title": "Send signed rental contract to landlord",
             "due": (now + timedelta(days=2)).date().isoformat()},
            {"title": "Renew gym membership"},
        ],
        "notes": [
            {"title": "Meetings", "body": "I prefer meetings after 10am, never earlier."},
            {"title": "Sundays", "body": "Rule: never schedule anything on Sundays. Family day."},
            {"title": "German course", "body": "Every Monday and Wednesday, 18:00-19:30."},
            {"title": "Landlord", "body": "Herr Schmidt, prefers email: schmidt@example.com"},
        ],
    }
