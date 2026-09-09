#!/usr/bin/env python
"""
Verification Script: reproduce_sales_logic.py

This script verifies that the admin sales reports correctly include:
- Bookings with status PAID or COMPLETED
- Bookings with status PENALTY only if penalty_status is 'paid'

Revenue is calculated as: grand_total + penalty_amount
"""

import os
import sys
from pathlib import Path

# Setup sys.path to locate Django project
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")

import django

django.setup()

from django.core.management import CommandError, call_command

if __name__ == "__main__":
    try:
        call_command("verify_sales_logic", *sys.argv[1:])
        sys.exit(0)
    except CommandError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
