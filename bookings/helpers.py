"""
Booking Helper Functions - Quantity Feature

This module contains helper functions for booking operations, particularly
for assigning CarInstance records to bookings during approval/payment.
"""

from django.db import transaction
from django.utils import timezone
from decimal import Decimal
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


def find_available_instance(car, for_update=False, pickup_date=None, return_date=None):
    """
    Find an available instance for a given car type.

    By default this is a read-only lookup and does not acquire database locks.
    If ``for_update=True`` the query will use select_for_update(skip_locked=True)
    and therefore must be executed inside a transaction.atomic() block.
    
    If pickup_date and return_date are provided, the function also excludes
    instances that are "shadow-locked" by PENDING_CONFIRMATION advance bookings
    for overlapping dates, preventing standard bookings from stealing reserved slots.

    Args:
        car: Car object to find instance for
        for_update (bool): Whether to lock the selected row for update
        pickup_date (date, optional): Requested pickup date for overlap check
        return_date (date, optional): Requested return date for overlap check

    Returns:
        CarInstance or None: First available instance, or None if none available
    """
    from rentals.models import CarInstance
    from bookings.models import Booking

    qs = CarInstance.objects.filter(
        car=car,
        status=CarInstance.Status.AVAILABLE
    ).order_by('mileage')
    
    # Exclude instances shadow-locked by advance bookings (if dates provided)
    if pickup_date and return_date:
        from django.conf import settings
        from datetime import timedelta
        
        # Calculate effective end date including buffer (e.g., Return Dec 24 + 2 Days = Dec 26)
        buffer_days = getattr(settings, 'ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS', 2)
        effective_return_date = return_date + timedelta(days=buffer_days)
        
        shadow_locked_ids = Booking.objects.filter(
            blocks_car_instance__car=car,
            status=Booking.Status.PENDING_CONFIRMATION,
            # Check overlap with effective range [pickup_date, effective_return_date]
            # Conflict if: Advance_Pickup < Effective_End AND Advance_Return > Pickup
            pickup_date__lt=effective_return_date,
            return_date__gt=pickup_date
        ).values_list('blocks_car_instance_id', flat=True)
        
        qs = qs.exclude(pk__in=shadow_locked_ids)

    if for_update:
        # Caller is responsible for wrapping this in transaction.atomic()
        qs = qs.select_for_update(skip_locked=True)

    return qs.first()


@transaction.atomic
def assign_car_instance_to_booking(booking):
    """
    Assigns an available CarInstance to a booking.
    
    This function should be called when a booking is approved or paid.
    It uses row-level locking to prevent race conditions when multiple
    staff members approve bookings simultaneously.
    
    Args:
        booking: Booking object to assign an instance to
    
    Returns:
        tuple: (success: bool, message: str)
            - success: True if assignment succeeded, False otherwise
            - message: Human-readable status message
    
    Business Rules:
        - Only assigns instances with status AVAILABLE
        - Selects instance with lowest mileage (wear distribution)
        - Uses select_for_update() for concurrency protection
        - Updates instance status to BOOKED
        - Transaction rolls back on any error
    
    Example:
        >>> from bookings.models import Booking
        >>> from bookings.helpers import assign_car_instance_to_booking
        >>> 
        >>> booking = Booking.objects.get(pk=123)
        >>> success, message = assign_car_instance_to_booking(booking)
        >>> if success:
        ...     print(f"Success: {message}")
        ... else:
        ...     print(f"Failed: {message}")
    """
    from rentals.models import CarInstance
    
    # Step 1: Lock and fetch available instance (lowest mileage first)
    # Using select_for_update() prevents concurrent assignment race conditions
    try:
        available_instance = CarInstance.objects.filter(
            car=booking.car,
            status=CarInstance.Status.AVAILABLE
        ).select_for_update().order_by('mileage').first()
    except Exception as e:
        return False, f"Database error while fetching instance: {str(e)}"
    
    # Step 2: Check if instance available
    if not available_instance:
        return False, f"No available instances found for {booking.car.brand} {booking.car.name}."
    
    # Step 3: Assign instance and update statuses
    try:
        booking.car_instance = available_instance
        available_instance.status = CarInstance.Status.BOOKED
        
        # Save both objects atomically
        booking.save(update_fields=['car_instance', 'updated_at'])
        available_instance.save(update_fields=['status', 'updated_at'])
        
        return True, f"Assigned instance {available_instance.plate_number} ({available_instance.mileage:,} km)"
    
    except Exception as e:
        # Transaction will automatically rollback due to @transaction.atomic
        return False, f"Error assigning instance: {str(e)}"


def check_driver_availability(car, pickup_date, return_date, exclude_booking_pk=None):
    """
    Returns the number of available driver slots for given dates.
    
    Driver availability is separate from vehicle instance availability.
    Each car type has a max_driver_bookings limit for concurrent driver services.
    
    Args:
        car: Car object to check driver availability for
        pickup_date: Start date of the rental period
        return_date: End date of the rental period
        exclude_booking_pk: Optional booking ID to exclude (for edit scenarios)
    
    Returns:
        int: Number of available driver slots (never negative)
    
    Example:
        >>> from rentals.models import Car
        >>> from bookings.helpers import check_driver_availability
        >>> from datetime import date
        >>> 
        >>> car = Car.objects.get(pk=1)
        >>> available_drivers = check_driver_availability(
        ...     car,
        ...     date(2025, 12, 1),
        ...     date(2025, 12, 5)
        ... )
        >>> print(f"Available drivers: {available_drivers}")
    """
    from bookings.models import Booking
    
    overlapping_driver_bookings = Booking.objects.filter(
        car=car,
        with_driver=True,
        status__in=[Booking.Status.PENDING, Booking.Status.APPROVED, Booking.Status.PAID],
        pickup_date__lt=return_date,
        return_date__gt=pickup_date
    )
    
    if exclude_booking_pk:
        overlapping_driver_bookings = overlapping_driver_bookings.exclude(pk=exclude_booking_pk)
    
    current_driver_bookings = overlapping_driver_bookings.count()
    max_drivers = car.max_driver_bookings
    available_slots = max(0, max_drivers - current_driver_bookings)
    
    return available_slots


def calculate_booking_costs(car, booking_details):
    """
    Calculate all costs associated with a booking.
    
    This helper centralizes the price calculation logic to ensure consistency
    across booking steps and prevent code duplication.
    
    Args:
        car: Car object with pricing information
        booking_details: Dictionary containing:
            - pickup_date: Date string in format YYYY-MM-DD
            - return_date: Date string in format YYYY-MM-DD
            - with_driver: Boolean indicating if driver is requested
            - payment_method: Payment method string
    
    Returns:
        dict: Dictionary containing:
            - number_of_days: Total rental days
            - weekday_days: Number of weekdays
            - weekend_days: Number of weekend days
            - total_price: Base car rental cost
            - driver_fee: Driver service cost (if applicable)
            - driver_weekday_rate: Rate for driver on weekdays
            - driver_weekend_rate: Rate for driver on weekends
            - convenience_fee: Online payment processing fee
            - grand_total: Final total cost
    """
    pickup_date_str = booking_details.get("pickup_date", "")
    return_date_str = booking_details.get("return_date", "")
    with_driver = booking_details.get("with_driver", False)
    payment_method = booking_details.get("payment_method", "")
    
    number_of_days = 0
    weekday_days = 0
    weekend_days = 0

    # Calculate days and weekday/weekend split
    if pickup_date_str and return_date_str:
        try:
            pickup_date = datetime.strptime(pickup_date_str, "%Y-%m-%d").date()
            return_date = datetime.strptime(return_date_str, "%Y-%m-%d").date()
            
            if return_date >= pickup_date:
                number_of_days = (return_date - pickup_date).days
                for i in range(number_of_days):
                    current_date = pickup_date + timezone.timedelta(days=i)
                    if current_date.weekday() >= 5:  # Saturday or Sunday
                        weekend_days += 1
                    else:
                        weekday_days += 1
            else:
                number_of_days = 0
        except ValueError:
            logger.error("Invalid date format in calculate_booking_costs.")
            number_of_days = 0
    
    # Default to 1 day minimum
    if number_of_days <= 0:
        number_of_days = 1
        try:
            temp_date = datetime.strptime(pickup_date_str, "%Y-%m-%d").date() if pickup_date_str else timezone.localdate()
            if temp_date.weekday() >= 5:
                weekend_days = 1
            else:
                weekday_days = 1
        except ValueError:
            weekday_days = 1

    # Calculate base rental price
    price_per_day = car.price
    total_price = price_per_day * Decimal(number_of_days)

    # Calculate driver fee with weekend/weekday rates
    driver_fee = Decimal('0.00')
    driver_weekday_rate = car.driver_price_per_day if car.driver_price_per_day else Decimal('1500.00')
    driver_weekend_rate = car.driver_weekend_rate if car.driver_weekend_rate else Decimal('2000.00')

    if with_driver:
        driver_fee = (Decimal(weekday_days) * driver_weekday_rate) + (Decimal(weekend_days) * driver_weekend_rate)

    # Calculate convenience fee (2.6% for online payment)
    base_for_fee = total_price + driver_fee
    convenience_fee = (base_for_fee * Decimal('0.026')).quantize(Decimal('0.01')) if payment_method == "online payment" else Decimal('0.00')
    
    # Calculate grand total
    grand_total = total_price + driver_fee + convenience_fee

    return {
        "number_of_days": number_of_days,
        "weekday_days": weekday_days,
        "weekend_days": weekend_days,
        "total_price": total_price,
        "driver_fee": driver_fee,
        "driver_weekday_rate": driver_weekday_rate,
        "driver_weekend_rate": driver_weekend_rate,
        "convenience_fee": convenience_fee,
        "grand_total": grand_total,
    }
    booked_drivers = overlapping_driver_bookings.count()
    available_drivers = car.max_driver_bookings - booked_drivers
    
    return max(0, available_drivers)


def cancel_booking_logic(booking, reason="Auto-cancelled due to payment timeout"):
    """
    Shared cancellation logic for a booking.
    
    This helper extracts the core cancellation steps (status update, instance freeing,
    notification) to be reused by both manual cancellation and auto-cancellation.
    
    Args:
        booking: Booking object to cancel
        reason: String explaining the cancellation reason
    
    Returns:
        bool: True if cancellation succeeded, False otherwise
    """
    from rentals.models import CarInstance
    from admin_panel.models import Notification
    from django.contrib.auth.models import User
    
    try:
        # 1. Update Booking status
        booking.status = booking.Status.CANCELED
        booking.save(update_fields=['status', 'updated_at'])
        
        # 2. Free the assigned car instance (if any)
        if booking.car_instance:
            booking.car_instance.status = CarInstance.Status.AVAILABLE
            booking.car_instance.save(update_fields=['status', 'updated_at'])
            logger.info(f"Freed CarInstance {booking.car_instance.plate_number} from cancelled booking {booking.id}")
        
        # 3. Free the assigned driver (if any)
        try:
            from rentals.models import Driver
            if booking.driver:
                booking.driver.status = Driver.Status.AVAILABLE
                booking.driver.save(update_fields=['status', 'updated_at'])
        except Exception:
            logger.exception("Failed to free driver for cancelled booking %s", booking.id)
        
        # 3. Create Notification for Admins
        admins = User.objects.filter(is_staff=True)
        for admin in admins:
            Notification.objects.create(
                user=admin,
                message=f"Booking #{booking.id} was auto-cancelled: {reason}",
                link=f"/admin_panel/adminBookings/?tab=bookings&status=canceled&highlight={booking.id}"
            )
        
        logger.info(f"Successfully cancelled booking {booking.id}: {reason}")
        return True
        
    except Exception as e:
        logger.error(f"Error in cancel_booking_logic for booking {booking.id}: {e}", exc_info=True)
        return False


def check_and_cancel_expired_bookings():
    """
    Check for approved bookings that have exceeded the expiry threshold and cancel them.
    
    This function implements a "lazy" expiration check that runs whenever either
    the customer or staff views the bookings, ensuring the state is always synchronized.
    
    Uses BOOKING_EXPIRY_SECONDS from Django settings to determine the expiry threshold.
    Only processes bookings with status=APPROVED and updated_at older than the threshold.
    
    Returns:
        int: Number of bookings that were cancelled
    """
    from django.conf import settings
    from datetime import timedelta
    from bookings.models import Booking
    
    # Get expiry threshold from settings (default to 60 seconds for demo)
    expiry_seconds = getattr(settings, 'BOOKING_EXPIRY_SECONDS', 60)
    expiry_threshold = timezone.now() - timedelta(seconds=expiry_seconds)
    
    # Query expired approved bookings
    expired_bookings = Booking.objects.filter(
        status=Booking.Status.APPROVED,
        updated_at__lt=expiry_threshold
    ).select_related('car_instance')
    
    cancelled_count = 0
    
    for booking in expired_bookings:
        # Use transaction.atomic to ensure data consistency
        with transaction.atomic():
            # Refresh the booking to get the latest state (in case of race condition)
            try:
                booking.refresh_from_db()
                # Double-check the status is still APPROVED
                if booking.status == Booking.Status.APPROVED:
                    if cancel_booking_logic(booking, reason="Payment not received within time limit"):
                        cancelled_count += 1
            except Booking.DoesNotExist:
                # Booking was deleted, skip
                continue
    
    if cancelled_count > 0:
        logger.info(f"Auto-cancelled {cancelled_count} expired booking(s)")
    
    return cancelled_count


# =============================================================================
# Receipt Generation Helper
# =============================================================================

def generate_receipt_for_booking(booking):
    """
    Generate or retrieve a Payment record with a receipt number for a booking.
    
    This helper function ensures idempotency - it will not regenerate a receipt
    if one already exists for the booking. It's used for both online payments
    and counter payments to provide a consistent receipt generation mechanism.
    
    Args:
        booking: Booking object to generate receipt for
    
    Returns:
        Payment: The Payment object with receipt_number populated
    
    Example:
        >>> from bookings.models import Booking
        >>> from bookings.helpers import generate_receipt_for_booking
        >>> 
        >>> booking = Booking.objects.get(pk=123)
        >>> payment = generate_receipt_for_booking(booking)
        >>> print(f"Receipt: {payment.receipt_number}")
    """
    from bookings.models import Payment
    from uuid import uuid4
    
    # Try to get existing payment record
    payment = getattr(booking, 'payment', None)
    
    if payment:
        # Payment record exists - check if receipt number needs to be generated
        if not payment.receipt_number:
            payment.receipt_number = uuid4()
            payment.status = 'succeeded'
            payment.save(update_fields=['receipt_number', 'status'])
            logger.info(f"Generated receipt number {payment.receipt_number} for existing Payment {payment.id}")
    else:
        # No payment record - create one with receipt number
        # Use a unique payment_intent_id for counter payments to avoid unique constraint
        counter_payment_intent_id = f"counter_{uuid4().hex}"
        payment = Payment.objects.create(
            booking=booking,
            amount=booking.grand_total,
            status='succeeded',
            payment_intent_id=counter_payment_intent_id,
            receipt_number=uuid4()
        )
        logger.info(f"Created new Payment {payment.id} with receipt {payment.receipt_number} for booking {booking.id}")
    
    return payment


# =============================================================================
# Form Validation Helpers
# =============================================================================

import re

def validate_ph_phone(phone):
    """
    Validate and normalize Philippines mobile phone number.
    
    Accepted formats:
    - 09XXXXXXXXX (11 digits starting with 09)
    - +639XXXXXXXXX (13 chars starting with +639)
    - 639XXXXXXXXX (12 digits starting with 639)
    
    Args:
        phone: Raw phone input string
        
    Returns:
        tuple: (is_valid: bool, normalized: str or None, error_msg: str or None)
        - normalized format is always 09XXXXXXXXX (11 digits)
    """
    if not phone:
        return (False, None, "Phone number is required.")
    
    # Remove spaces, dashes, parentheses
    cleaned = re.sub(r'[\s\-\(\)]+', '', phone.strip())
    
    # Pattern matching with normalization
    patterns = [
        (r'^09\d{9}$', lambda p: p),                      # 09XXXXXXXXX -> as-is
        (r'^\+639\d{9}$', lambda p: '0' + p[3:]),         # +639XXXXXXXXX -> 09XXXXXXXXX
        (r'^639\d{9}$', lambda p: '0' + p[2:]),           # 639XXXXXXXXX -> 09XXXXXXXXX
    ]
    
    for pattern, normalizer in patterns:
        if re.match(pattern, cleaned):
            return (True, normalizer(cleaned), None)
    
    return (
        False, 
        None, 
        "Enter a valid PH mobile number (e.g., 09171234567)"
    )


def validate_name(name, field_label="Name"):
    """
    Validate name field for booking forms.
    
    Rules:
    - Required (min 2 characters)
    - Max 50 characters
    - Only letters, spaces, hyphens, and apostrophes allowed
    - No numbers or special characters
    
    Args:
        name: Raw name input string
        field_label: Label for error messages (e.g., "First Name", "Last Name")
        
    Returns:
        tuple: (is_valid: bool, error_msg: str or None)
    """
    if not name or len(name.strip()) < 2:
        return (False, f"{field_label} must be at least 2 characters.")
    
    name = name.strip()
    
    if len(name) > 50:
        return (False, f"{field_label} must be less than 50 characters.")
    
    # Allow letters (including accented), spaces, hyphens, apostrophes
    if not re.match(r"^[a-zA-ZÀ-ÿ\s\-']+$", name):
        return (False, f"{field_label} can only contain letters, spaces, and hyphens.")
    
    return (True, None)


def format_ph_phone_display(phone):
    """
    Format a normalized PH phone number for display.
    
    Args:
        phone: Normalized phone (09XXXXXXXXX format)
        
    Returns:
        str: Formatted as 0917-123-4567
    """
    if not phone or len(phone) != 11:
        return phone
    
    return f"{phone[:4]}-{phone[4:7]}-{phone[7:]}"
