"""Month arithmetic on first-of-month dates, independent of locale and timezone."""

from __future__ import annotations

from datetime import date


def parse_month(text: str) -> date:
    year, month = text.split("-")[:2]
    return date(int(year), int(month), 1)


def add_months(start: date, months: int) -> date:
    total = start.year * 12 + (start.month - 1) + months
    return date(total // 12, total % 12 + 1, 1)


def months_between(first: date, last: date) -> int:
    """Whole months from `first` to `last` (positive when `last` is later)."""
    return (last.year - first.year) * 12 + (last.month - first.month)
