"""
Booking Services Module - Advance Booking Logic

This module contains the service layer for booking operations, particularly
for handling the complex business logic of Advance Bookings.

Design Pattern: Service Layer
- Keeps Views thin by delegating complex logic here
- Encapsulates transactions and concurrency controls
- Provides a clean API for booking operations
"""

from django.db import transaction
from django.utils import timezone
from django.conf import settings
from datetime import timedelta
import logging

logger = logging.getLogger(__name__)


class AdvanceBookingService:
    """
    Service for handling Advance Booking creation and lifecycle.
    
    An "Advance Booking" is a reservation made for a vehicle that is
    currently IN_USE but will be available by the requested pickup date.
    
    Key Responsibilities:
    - Check advance booking eligibility
    - Create PENDING_CONFIRMATION bookings with shadow locking
    - Manage grace period transitions
    - Handle notifications to active renters
    """
    
    @staticmethod
    def check_advance_eligibility(car, pickup_date, return_date):
        """
        Check if advance booking is possible for a given car and date range.
        
        Args:
            car: Car model instance
            pickup_date: Requested pickup date (date object)
            return_date: Requested return date (date object)
            
        Returns:
            dict: {
                'is_eligible': bool,
                'eligible_instances': list of CarInstance,
                'active_bookings': list of active bookings being waited on,
                'earliest_available': earliest date any instance will be free
            }
        """
        from apps.rentals.models import CarInstance
        
        eligible_instances = []
        active_bookings = []
        earliest_available = None
        
        # Get all instances for this car
        instances = CarInstance.objects.filter(car=car)
        
        for instance in instances:
            is_available, active_booking = instance.will_be_available_by(pickup_date)
            
            if is_available:
                # Check if instance is NOT already blocked by another advance booking
                if not AdvanceBookingService._is_instance_blocked(instance, pickup_date, return_date):
                    eligible_instances.append(instance)
                    if active_booking:
                        active_bookings.append(active_booking)
            elif active_booking:
                # Track earliest available for UI messaging
                turnaround_hours = getattr(settings, 'ADVANCE_BOOKING_TURNAROUND_HOURS', 24)
                instance_earliest = active_booking.return_date + timedelta(hours=turnaround_hours)
                if earliest_available is None or instance_earliest < earliest_available:
                    earliest_available = instance_earliest
        
        return {
            'is_eligible': len(eligible_instances) > 0,
            'eligible_instances': eligible_instances,
            'active_bookings': active_bookings,
            'earliest_available': earliest_available
        }
    
    @staticmethod
    def _is_instance_blocked(instance, pickup_date, return_date):
        """
        Check if an instance is already blocked by another advance booking
        for overlapping dates.
        """
        from apps.bookings.models import Booking
        
        return Booking.objects.filter(
            blocks_car_instance=instance,
            pickup_date__lt=return_date,
            return_date__gt=pickup_date,
            status__in=[
                Booking.Status.PENDING_CONFIRMATION,
                Booking.Status.PENDING,
                Booking.Status.APPROVED,
                Booking.Status.PAID
            ]
        ).exists()
    
    @staticmethod
    @transaction.atomic
    def create_advance_booking(user, car, booking_data, selected_instance=None):
        """
        Create an advance booking with proper locking and status.
        
        This method:
        1. Locks a specific car instance for the future (shadow lock)
        2. Creates booking with PENDING_CONFIRMATION status
        3. Links to the active booking being waited on
        4. Sets grace period expiry
        
        Args:
            user: User making the booking
            car: Car being booked
            booking_data: dict with booking details (dates, payment_method, etc.)
            selected_instance: Optional specific instance to lock (for UI selection)
            
        Returns:
            tuple: (success: bool, booking_or_error: Booking or str)
        """
        from apps.bookings.models import Booking, AdvanceBookingRequest
        from apps.rentals.models import CarInstance
        
        try:
            pickup_date = booking_data['pickup_date']
            return_date = booking_data['return_date']
            
            # 1. Find eligible instance (with row lock)
            if selected_instance:
                # Lock the specific instance
                instance = CarInstance.objects.select_for_update(skip_locked=True).filter(
                    pk=selected_instance.pk,
                    car=car
                ).first()
            else:
                # Find best available instance
                eligibility = AdvanceBookingService.check_advance_eligibility(
                    car, pickup_date, return_date
                )
                if not eligibility['is_eligible']:
                    return (False, "No eligible instances for advance booking")
                
                # Lock the first eligible instance
                instance = CarInstance.objects.select_for_update(skip_locked=True).filter(
                    pk=eligibility['eligible_instances'][0].pk
                ).first()
            
            if not instance:
                return (False, "Instance is no longer available for advance booking")
            
            # 2. Re-verify eligibility after lock
            is_available, active_booking = instance.will_be_available_by(pickup_date)
            if not is_available:
                return (False, "Instance is no longer available for the requested dates")
            
            # Check for conflicts created during our transaction
            if AdvanceBookingService._is_instance_blocked(instance, pickup_date, return_date):
                return (False, "Another booking has already reserved this slot")
            
            # 3. Calculate grace period (default 48 hours)
            grace_hours = getattr(settings, 'ADVANCE_BOOKING_GRACE_HOURS', 48)
            grace_period_expires = timezone.now() + timedelta(hours=grace_hours)
            
            # 4. Create the booking
            booking = Booking(
                user=user,
                car=car,
                pickup_date=pickup_date,
                return_date=return_date,
                pickup_time=booking_data.get('pickup_time'),
                pickup_location=booking_data.get('pickup_location'),
                payment_method=booking_data.get('payment_method'),
                with_driver=booking_data.get('with_driver', False),
                daily_rate=car.price,
                number_of_days=(return_date - pickup_date).days or 1,
                status=Booking.Status.PENDING_CONFIRMATION,
                is_advance_booking=True,
                blocks_car_instance=instance,
                grace_period_expires=grace_period_expires,
                conflicting_with_active_booking=active_booking
            )
            booking.save()
            
            # 5. Create audit trail
            AdvanceBookingRequest.objects.create(
                booking=booking,
                active_renter_booking=active_booking,
                status=AdvanceBookingRequest.Status.PENDING
            )
            
            logger.info(
                f"Created advance booking #{booking.id} for user {user.username}, "
                f"blocking instance {instance.plate_number} for {pickup_date} - {return_date}"
            )
            
            return (True, booking)
            
        except Exception as e:
            logger.error(f"Error creating advance booking: {e}", exc_info=True)
            return (False, str(e))
    
    @staticmethod
    def confirm_advance_booking(booking):
        """
        Transition a PENDING_CONFIRMATION booking to PENDING status.
        
        Called when:
        - Active renter confirms they will return on time
        - Grace period expires (auto-confirmation)
        - Admin force-confirms
        """
        from apps.bookings.models import Booking
        
        if booking.status != Booking.Status.PENDING_CONFIRMATION:
            return (False, "Booking is not in PENDING_CONFIRMATION status")
        
        try:
            booking.status = Booking.Status.PENDING
            booking.save(update_fields=['status', 'updated_at'])
            
            # Update audit trail
            if hasattr(booking, 'advance_request'):
                booking.advance_request.status = 'auto_confirmed'
                booking.advance_request.save(update_fields=['status', 'updated_at'])
            
            logger.info(f"Confirmed advance booking #{booking.id}")
            return (True, booking)
            
        except Exception as e:
            logger.error(f"Error confirming advance booking: {e}", exc_info=True)
            return (False, str(e))
    
    @staticmethod
    def wake_up_advance_booking(completed_booking):
        """
        Wake up advance bookings that were waiting for this rental to complete.
        
        Called when a rental is marked as COMPLETED. This method:
        1. Finds any advance bookings linked to the completed booking
        2. Updates their status from PENDING_CONFIRMATION to PENDING
        3. Sends notifications to the waiting customers
        
        Args:
            completed_booking: The booking that was just completed
            
        Returns:
            list: List of advance bookings that were woken up
        """
        from apps.bookings.models import Booking, AdvanceBookingRequest
        from apps.admin_panel.models import Notification
        from django.urls import reverse
        
        woken_bookings = []
        
        try:
            # Find advance bookings waiting on this completed booking
            waiting_bookings = Booking.objects.filter(
                conflicting_with_active_booking=completed_booking,
                status=Booking.Status.PENDING_CONFIRMATION
            )
            
            for advance_booking in waiting_bookings:
                # 1. Update status to PENDING (ready for approval/payment)
                advance_booking.status = Booking.Status.PENDING
                advance_booking.save(update_fields=['status', 'updated_at'])
                
                # 2. Update the AdvanceBookingRequest audit trail
                try:
                    if hasattr(advance_booking, 'advance_request'):
                        advance_booking.advance_request.status = AdvanceBookingRequest.Status.AUTO_CONFIRMED
                        advance_booking.advance_request.save(update_fields=['status', 'updated_at'])
                except Exception as e:
                    logger.warning(f"Could not update AdvanceBookingRequest for booking #{advance_booking.id}: {e}")
                
                # 3. Send notification to the waiting customer
                try:
                    booking_list_url = reverse('booking_list')
                    Notification.objects.create(
                        user=advance_booking.user,
                        audience=Notification.Audience.CUSTOMER,
                        notification_type=Notification.NotificationType.BOOKING_UPDATE,
                        title="Your Reserved Car Has Returned!",
                        message=f"Great news! The {advance_booking.car.name} you reserved is now back. "
                                f"Please review and confirm your booking #{advance_booking.id}.",
                        link=f"{booking_list_url}?highlight={advance_booking.id}",
                        related_booking_id=advance_booking.id,
                        icon='fa-car',
                        color='green',
                        priority=1,
                    )
                except Exception as e:
                    logger.warning(f"Could not create notification for advance booking #{advance_booking.id}: {e}")
                
                woken_bookings.append(advance_booking)
                logger.info(
                    f"Woke up advance booking #{advance_booking.id} for user {advance_booking.user.username} "
                    f"(was waiting on booking #{completed_booking.id})"
                )
            
            return woken_bookings
            
        except Exception as e:
            logger.error(f"Error waking up advance bookings for completed booking #{completed_booking.id}: {e}", exc_info=True)
            return []
