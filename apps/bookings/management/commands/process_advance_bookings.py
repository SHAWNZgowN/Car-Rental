"""
Management Command: process_advance_bookings

Processes advance bookings with expired grace periods by transitioning
them from PENDING_CONFIRMATION to PENDING status via AdvanceBookingLifecycleService.
"""

from django.core.management.base import BaseCommand

from apps.bookings.services.advance_lifecycle import AdvanceBookingLifecycleService


class Command(BaseCommand):
    help = "Process advance bookings with expired grace periods"

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be processed without making changes",
        )

    def handle(self, *args, **options):
        dry_run = options.get("dry_run", False)
        if dry_run:
            self.stdout.write(self.style.WARNING("DRY RUN - No changes will be made."))

        summary = AdvanceBookingLifecycleService.process_expired_grace_periods(
            dry_run=dry_run
        )

        if summary["total"] == 0:
            self.stdout.write(
                self.style.SUCCESS("No expired grace period bookings found.")
            )
            return

        self.stdout.write(
            f"Found {summary['total']} booking(s) with expired grace periods."
        )
        if dry_run:
            return

        self.stdout.write(
            self.style.SUCCESS(
                f"Completed: {summary['confirmed']} confirmed, {summary['errors']} errors."
            )
        )
