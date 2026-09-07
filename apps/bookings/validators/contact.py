"""Validation and normalization helpers for booking contact data."""

import re


def validate_ph_phone(phone):
    """Validate and normalize a Philippines mobile phone number."""
    if not phone:
        return (False, None, "Phone number is required.")

    cleaned = re.sub(r"[\s\-\(\)]+", "", phone.strip())
    patterns = [
        (r"^09\d{9}$", lambda p: p),
        (r"^\+639\d{9}$", lambda p: "0" + p[3:]),
        (r"^639\d{9}$", lambda p: "0" + p[2:]),
    ]

    for pattern, normalizer in patterns:
        if re.match(pattern, cleaned):
            return (True, normalizer(cleaned), None)

    return (
        False,
        None,
        "Enter a valid PH mobile number (e.g., 09171234567)",
    )


def validate_name(name, field_label="Name"):
    """Validate a person-name field for booking forms."""
    if not name or len(name.strip()) < 2:
        return (False, f"{field_label} must be at least 2 characters.")

    name = name.strip()
    if len(name) > 50:
        return (False, f"{field_label} must be less than 50 characters.")

    if not re.match(r"^[a-zA-ZÀ-ÿ\s\-']+$", name):
        return (
            False,
            f"{field_label} can only contain letters, spaces, and hyphens.",
        )

    return (True, None)


def format_ph_phone_display(phone):
    """Format a normalized PH phone number for display."""
    if not phone or len(phone) != 11:
        return phone

    return f"{phone[:4]}-{phone[4:7]}-{phone[7:]}"
