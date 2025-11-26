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
import django
from decimal import Decimal

# Setup Django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.db.models import Q, Sum, F
from django.contrib.auth.models import User
from bookings.models import Booking, PickupLocation
from rentals.models import Car
from datetime import date, timedelta


def cleanup_test_bookings(test_user):
    """Remove test bookings created by this script."""
    Booking.objects.filter(user=test_user).delete()


def create_test_data():
    """
    Create test bookings to verify sales logic:
    1. PAID booking - should be counted
    2. COMPLETED booking - should be counted
    3. PENALTY booking with penalty_status='unpaid' - should be EXCLUDED
    4. PENALTY booking with penalty_status='paid' - should be COUNTED
    """
    # Get or create test user
    test_user, _ = User.objects.get_or_create(
        username='sales_test_user',
        defaults={'email': 'sales_test@example.com'}
    )
    
    # Cleanup any existing test bookings
    cleanup_test_bookings(test_user)
    
    # Get a car and pickup location for testing
    car = Car.objects.first()
    if not car:
        print("ERROR: No cars found in the database. Please seed the database first.")
        sys.exit(1)
    
    pickup_location = PickupLocation.objects.first()
    if not pickup_location:
        print("ERROR: No pickup locations found. Please seed the database first.")
        sys.exit(1)
    
    today = date.today()
    
    # Common booking data
    base_booking_data = {
        'user': test_user,
        'car': car,
        'pickup_date': today,
        'return_date': today + timedelta(days=1),
        'pickup_time': '09:00',
        'pickup_location': pickup_location,
        'payment_method': 'online payment',
        'with_driver': False,
        'daily_rate': Decimal('1000.00'),
        'number_of_days': 1,
    }
    
    # Test Case 1: PAID booking (grand_total=1026.00, penalty_amount=0)
    booking1 = Booking.objects.create(
        **base_booking_data,
        status=Booking.Status.PAID,
        penalty_status='none',
        penalty_amount=Decimal('0.00'),
    )
    print(f"Created PAID booking: ID={booking1.id}, grand_total={booking1.grand_total}, penalty_amount={booking1.penalty_amount}")
    
    # Test Case 2: COMPLETED booking (grand_total=1026.00, penalty_amount=0)
    booking2 = Booking.objects.create(
        **base_booking_data,
        status=Booking.Status.COMPLETED,
        penalty_status='none',
        penalty_amount=Decimal('0.00'),
    )
    print(f"Created COMPLETED booking: ID={booking2.id}, grand_total={booking2.grand_total}, penalty_amount={booking2.penalty_amount}")
    
    # Test Case 3: PENALTY booking with penalty_status='unpaid' - should be EXCLUDED
    booking3 = Booking.objects.create(
        **base_booking_data,
        status=Booking.Status.PENALTY,
        penalty_status='unpaid',
        penalty_amount=Decimal('500.00'),
    )
    print(f"Created PENALTY (unpaid) booking: ID={booking3.id}, grand_total={booking3.grand_total}, penalty_amount={booking3.penalty_amount}")
    
    # Test Case 4: PENALTY booking with penalty_status='paid' - should be COUNTED
    booking4 = Booking.objects.create(
        **base_booking_data,
        status=Booking.Status.PENALTY,
        penalty_status='paid',
        penalty_amount=Decimal('300.00'),
    )
    print(f"Created PENALTY (paid) booking: ID={booking4.id}, grand_total={booking4.grand_total}, penalty_amount={booking4.penalty_amount}")
    
    return test_user, [booking1, booking2, booking3, booking4]


def run_sales_query(test_user):
    """
    Run the same sales query used in adminReport view.
    """
    sales_filter = (
        Q(status__in=['paid', 'completed']) |
        Q(status='penalty', penalty_status='paid')
    )
    
    total = Booking.objects.filter(
        sales_filter,
        user=test_user,  # Filter to only our test bookings
    ).aggregate(total=Sum(F('grand_total') + F('penalty_amount')))['total'] or Decimal('0')
    
    return total


def verify_sales_logic():
    """
    Main verification function.
    """
    print("=" * 60)
    print("SALES LOGIC VERIFICATION SCRIPT")
    print("=" * 60)
    print()
    
    # Create test data
    print("Creating test bookings...")
    test_user, bookings = create_test_data()
    print()
    
    # Calculate expected total
    # PAID: grand_total (1026.00) + penalty_amount (0.00) = 1026.00
    # COMPLETED: grand_total (1026.00) + penalty_amount (0.00) = 1026.00
    # PENALTY (unpaid): EXCLUDED
    # PENALTY (paid): grand_total (1026.00) + penalty_amount (300.00) = 1326.00
    
    booking1_contribution = bookings[0].grand_total + bookings[0].penalty_amount
    booking2_contribution = bookings[1].grand_total + bookings[1].penalty_amount
    # booking3 is excluded (penalty_status='unpaid')
    booking4_contribution = bookings[3].grand_total + bookings[3].penalty_amount
    
    expected_total = booking1_contribution + booking2_contribution + booking4_contribution
    
    print("Expected contributions:")
    print(f"  PAID booking:           {booking1_contribution}")
    print(f"  COMPLETED booking:      {booking2_contribution}")
    print(f"  PENALTY (unpaid):       EXCLUDED")
    print(f"  PENALTY (paid):         {booking4_contribution}")
    print(f"  ---------------------------------")
    print(f"  Expected Total:         {expected_total}")
    print()
    
    # Run the sales query
    print("Running sales query...")
    actual_total = run_sales_query(test_user)
    print(f"  Actual Total:           {actual_total}")
    print()
    
    # Verify
    if actual_total == expected_total:
        print("✅ SUCCESS: Sales logic is working correctly!")
        result = True
    else:
        print(f"❌ FAILURE: Expected {expected_total}, got {actual_total}")
        result = False
    
    # Cleanup
    print()
    print("Cleaning up test data...")
    cleanup_test_bookings(test_user)
    test_user.delete()
    print("Done.")
    
    return result


if __name__ == '__main__':
    success = verify_sales_logic()
    sys.exit(0 if success else 1)
