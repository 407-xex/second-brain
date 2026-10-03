"""Use the computer's current, timezone-aware local clock."""

from datetime import datetime


def local_now():
    return datetime.now().astimezone()
