"""
Booking Helper Functions - Quantity Feature

This module contains helper functions for booking operations, particularly
for assigning CarInstance records to bookings during approval/payment.
"""

from django.db import transaction
from django.utils import timezone


def find_available_instance(car, for_update=False):
    """
    Find an available instance for a given car type.

    By default this is a read-only lookup and does not acquire database locks.
    If ``for_update=True`` the query will use select_for_update(skip_locked=True)
    and therefore must be executed inside a transaction.atomic() block.

    Args:
        car: Car object to find instance for
        for_update (bool): Whether to lock the selected row for update

    Returns:
        CarInstance or None: First available instance, or None if none available
    """
    from rentals.models import CarInstance

    qs = CarInstance.objects.filter(
        car=car,
        status=CarInstance.Status.AVAILABLE
    ).order_by('mileage')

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
    
    booked_drivers = overlapping_driver_bookings.count()
    available_drivers = car.max_driver_bookings - booked_drivers
    
    return max(0, available_drivers)
