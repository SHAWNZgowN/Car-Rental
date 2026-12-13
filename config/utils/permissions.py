"""Shared cross-app authorization helpers."""

from __future__ import annotations


def is_staff_member(user) -> bool:
    """Return True for authenticated staff users (is_staff, is_superuser, or Staff group)."""
    if not user or not user.is_authenticated:
        return False
    return bool(
        user.is_staff
        or user.is_superuser
        or user.groups.filter(name="Staff").exists()
    )
