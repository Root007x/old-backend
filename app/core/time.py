"""Shared UTC time helpers."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


def start_of_utc_day() -> datetime:
    return utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
