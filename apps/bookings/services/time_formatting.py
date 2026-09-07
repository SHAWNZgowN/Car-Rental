"""Time-format helpers shared across booking flows."""

from datetime import datetime


def format_time_24_hour(time_str_12hr):
    if not time_str_12hr:
        return ""
    try:
        time_obj = datetime.strptime(time_str_12hr, "%I:%M %p").time()
        return time_obj.strftime("%H:%M")
    except ValueError:
        return ""


def format_time_12_hour(time_str_24hr):
    if not time_str_24hr:
        return ""
    try:
        time_obj = datetime.strptime(time_str_24hr, "%H:%M").time()
        return time_obj.strftime("%I:%M %p").lstrip("0")
    except ValueError:
        return ""
