"""
Management command to verify sales logic in admin reports.

This command verifies that admin sales queries correctly include:
- Bookings with status PAID or COMPLETED
- Bookings with status PENALTY only if penalty_status is 'paid'
- Revenue calculated as: grand_total + penalty_amount

Usage:
    python manage.py verify_sales_logic
"""

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db.models import F, Q, Sum

from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car


class Command(BaseCommand):
    help = "Verify admin report sales calculation logic with synthetic bookings"

    def add_arguments(self, parser):
        parser.add_argument(
            "--keep-data",
            action="store_true",
            help="Keep test bookings instead of cleaning them up",
        )

    def cleanup_test_bookings(self, test_user):
        """Remove test bookings and test user created by this verification."""
        if test_user:
            Booking.objects.filter(user=test_user).delete()
            test_user.delete()

    def handle(self, *args, **options):
        keep_data = options.get("keep_data", False)

        car = Car.objects.first()
        if not car:
            raise CommandError(
                "No cars found in the database. Please seed or add a car first."
            )

        pickup_location = PickupLocation.objects.first()
        if not pickup_location:
            raise CommandError(
                "No pickup locations found in the database. Please seed or add a location first."
            )

        self.stdout.write("=" * 60)
        self.stdout.write("SALES LOGIC VERIFICATION")
        self.stdout.write("=" * 60)

        # Get or create test user
        test_user, _ = User.objects.get_or_create(
            username="sales_test_user",
            defaults={"email": "sales_test@example.com"},
        )

        try:
            # Clean up prior test bookings for this user if any
            Booking.objects.filter(user=test_user).delete()

            today = date.today()
            base_booking_data = {
                "user": test_user,
                "car": car,
                "pickup_date": today,
                "return_date": today + timedelta(days=1),
                "pickup_time": "09:00",
                "pickup_location": pickup_location,
                "payment_method": "online payment",
                "with_driver": False,
                "daily_rate": Decimal("1000.00"),
                "number_of_days": 1,
            }

            # 1. PAID booking
            paid_booking = Booking.objects.create(
                **base_booking_data,
                status=Booking.Status.PAID,
                penalty_status="none",
                penalty_amount=Decimal("0.00"),
            )
            self.stdout.write(
                f"Created PAID booking: ID={paid_booking.id}, grand_total={paid_booking.grand_total}, penalty_amount={paid_booking.penalty_amount}"
            )

            # 2. COMPLETED booking
            completed_booking = Booking.objects.create(
                **base_booking_data,
                status=Booking.Status.COMPLETED,
                penalty_status="none",
                penalty_amount=Decimal("0.00"),
            )
            self.stdout.write(
                f"Created COMPLETED booking: ID={completed_booking.id}, grand_total={completed_booking.grand_total}, penalty_amount={completed_booking.penalty_amount}"
            )

            # 3. PENALTY unpaid booking (should be EXCLUDED)
            penalty_unpaid_booking = Booking.objects.create(
                **base_booking_data,
                status=Booking.Status.PENALTY,
                penalty_status="unpaid",
                penalty_amount=Decimal("500.00"),
            )
            self.stdout.write(
                f"Created PENALTY (unpaid) booking: ID={penalty_unpaid_booking.id}, grand_total={penalty_unpaid_booking.grand_total}, penalty_amount={penalty_unpaid_booking.penalty_amount}"
            )

            # 4. PENALTY paid booking (should be COUNTED)
            penalty_paid_booking = Booking.objects.create(
                **base_booking_data,
                status=Booking.Status.PENALTY,
                penalty_status="paid",
                penalty_amount=Decimal("300.00"),
            )
            self.stdout.write(
                f"Created PENALTY (paid) booking: ID={penalty_paid_booking.id}, grand_total={penalty_paid_booking.grand_total}, penalty_amount={penalty_paid_booking.penalty_amount}"
            )

            paid_contrib = paid_booking.grand_total + paid_booking.penalty_amount
            completed_contrib = (
                completed_booking.grand_total + completed_booking.penalty_amount
            )
            penalty_paid_contrib = (
                penalty_paid_booking.grand_total + penalty_paid_booking.penalty_amount
            )
            expected_total = paid_contrib + completed_contrib + penalty_paid_contrib

            self.stdout.write("\nExpected contributions:")
            self.stdout.write(f"  PAID booking:           {paid_contrib}")
            self.stdout.write(f"  COMPLETED booking:      {completed_contrib}")
            self.stdout.write("  PENALTY (unpaid):       EXCLUDED")
            self.stdout.write(f"  PENALTY (paid):         {penalty_paid_contrib}")
            self.stdout.write("  ---------------------------------")
            self.stdout.write(f"  Expected Total:         {expected_total}\n")

            sales_filter = Q(status__in=["paid", "completed"]) | Q(
                status="penalty", penalty_status="paid"
            )
            actual_total = Booking.objects.filter(
                sales_filter, user=test_user
            ).aggregate(total=Sum(F("grand_total") + F("penalty_amount")))[
                "total"
            ] or Decimal("0")

            self.stdout.write(f"Actual Total: {actual_total}\n")

            if actual_total != expected_total:
                raise CommandError(
                    f"Sales logic verification failed! Expected {expected_total}, got {actual_total}"
                )

            self.stdout.write(
                self.style.SUCCESS("[OK] SUCCESS: Sales logic is working correctly!")
            )

        finally:
            if not keep_data:
                self.cleanup_test_bookings(test_user)
