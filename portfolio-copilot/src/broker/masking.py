"""Masking helpers so account numbers never appear in full in runtime output."""

from __future__ import annotations


def mask_account_number(number: str) -> str:
    """Return ``****1234`` style masking; short or empty input is fully masked."""
    digits = "".join(ch for ch in str(number) if ch.isalnum())
    if len(digits) <= 4:
        return "****"
    return f"****{digits[-4:]}"
