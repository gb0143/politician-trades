from __future__ import annotations

import re


def parse_bounds(amount_text: str | None) -> tuple[int | None, int | None]:
    """Parse an amount range like '$1,001 - $15,000' to (low, high)."""
    if not amount_text:
        return None, None
    normalized = amount_text.replace("$", "").replace("•", "-").replace("–", "-").replace("—", "-")
    parts = normalized.split("-", 1)
    values: list[int] = []
    for part in parts:
        digits = re.sub(r"[,.]", "", part.strip())
        if digits.isdigit() and 1 <= len(digits) <= 12:
            values.append(int(digits))
    if not values:
        return None, None
    if len(values) == 1:
        return values[0], values[0]
    return values[0], values[1]


def mid(low: int | None, high: int | None) -> float | None:
    if low is None or high is None:
        return None
    return (low + high) / 2
