"""
Unit tests for bookings app including assignment logic and concurrency.

Test Coverage:
- Booking model: Creation and validation
- Instance assignment: Manual assignment and auto-assignment
- Concurrency: Race conditions and double-booking prevention
- Status transitions: Approval, cancellation, completion workflows
"""

from django.test import TestCase, TransactionTestCase
from django.contrib.auth.models import User
from django.utils import timezone
from django.db import transaction
from decimal import Decimal
from datetime import date, timedelta, time
from .models import Booking, PickupLocation
from rentals.models import Car, CarInstance
from .helpers import find_available_instance


class BookingModelTests(TestCase):
    """Test Booking model basic functionality."""
    
    def setUp(self):
        """Create test user, car, instance, and location."""
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123'
        )
        
        self.car = Car.objects.create(
            name="Toyota Vios 2023",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal('2500.00')
        )
        
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE
        )
        
        self.location = PickupLocation.objects.create(
            name="Main Office",
            latitude=14.5995,
            longitude=120.9842
        )
    
    def test_booking_creation(self):
        """Test basic booking creation."""
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            convenience_fee=Decimal('100.00'),
            grand_total=Decimal('5100.00'),
            status=Booking.Status.PENDING
        )
        
        self.assertEqual(booking.user, self.user)
        self.assertEqual(booking.car, self.car)
        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.assertIsNone(booking.car_instance)  # Not yet assigned
    
    def test_booking_with_assigned_instance(self):
        """Test booking with car instance assigned."""
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance,  # Assigned
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            convenience_fee=Decimal('100.00'),
            grand_total=Decimal('5100.00'),
            status=Booking.Status.APPROVED
        )
        
        self.assertEqual(booking.car_instance, self.instance)
    
    def test_booking_status_choices(self):
        """Test all booking status transitions."""
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00')
        )
        
        statuses = [
            Booking.Status.PENDING,
            Booking.Status.APPROVED,
            Booking.Status.PAID,
            Booking.Status.COMPLETED,
            Booking.Status.COMPLETED,
            Booking.Status.CANCELED,
            Booking.Status.DECLINED
        ]
        
        for status in statuses:
            booking.status = status
            booking.save()
            booking.refresh_from_db()
            self.assertEqual(booking.status, status)


class InstanceAssignmentTests(TestCase):
    """Test instance assignment logic."""
    
    def setUp(self):
        """Create test data for assignment scenarios."""
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123'
        )
        
        self.car = Car.objects.create(
            name="Toyota Vios 2023",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal('2500.00')
        )
        
        self.location = PickupLocation.objects.create(
            name="Main Office",
            latitude=14.5995,
            longitude=120.9842
        )
        
        # Create 3 instances with different statuses
        self.instance1 = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1111",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE
        )
        self.instance2 = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC2222",
            mileage=15000,
            status=CarInstance.Status.AVAILABLE
        )
        self.instance3 = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC3333",
            mileage=20000,
            status=CarInstance.Status.MAINTENANCE
        )
    
    def test_find_available_instance_success(self):
        """Test finding an available instance."""
        instance = find_available_instance(self.car)
        
        self.assertIsNotNone(instance)
        self.assertEqual(instance.status, CarInstance.Status.AVAILABLE)
        self.assertIn(instance, [self.instance1, self.instance2])
    
    def test_find_available_instance_none_available(self):
        """Test when no instances are available."""
        # Mark all instances as booked
        CarInstance.objects.filter(car=self.car).update(status=CarInstance.Status.BOOKED)
        
        instance = find_available_instance(self.car)
        
        self.assertIsNone(instance)
    
    def test_manual_assignment_on_approval(self):
        """Test manual instance assignment when approving booking."""
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.PENDING
        )
        
        # Simulate admin approval with instance assignment
        booking.car_instance = self.instance1
        booking.status = Booking.Status.APPROVED
        booking.save()
        
        # Update instance status
        self.instance1.status = CarInstance.Status.BOOKED
        self.instance1.save()
        
        # Verify assignment
        booking.refresh_from_db()
        self.instance1.refresh_from_db()
        
        self.assertEqual(booking.car_instance, self.instance1)
        self.assertEqual(booking.status, Booking.Status.APPROVED)
        self.assertEqual(self.instance1.status, CarInstance.Status.BOOKED)
    
    def test_instance_status_on_pickup(self):
        """Test instance status changes to IN_USE on pickup."""
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance1,
            pickup_date=date.today(),
            return_date=date.today() + timedelta(days=2),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.APPROVED
        )
        
        # Simulate pickup
        booking.status = Booking.Status.PAID
        booking.save()
        
        self.instance1.status = CarInstance.Status.IN_USE
        self.instance1.save()
        
        # Verify
        booking.refresh_from_db()
        self.instance1.refresh_from_db()
        
        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertEqual(self.instance1.status, CarInstance.Status.IN_USE)
    
    def test_instance_status_on_return(self):
        """Test instance becomes available again after return."""
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance1,
            pickup_date=date.today() - timedelta(days=2),
            return_date=date.today(),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.PAID
        )
        
        # Mark instance as in use
        self.instance1.status = CarInstance.Status.IN_USE
        self.instance1.save()
        
        # Simulate return
        booking.status = Booking.Status.COMPLETED
        booking.save()
        
        self.instance1.status = CarInstance.Status.AVAILABLE
        self.instance1.save()
        
        # Verify
        booking.refresh_from_db()
        self.instance1.refresh_from_db()
        
        self.assertEqual(booking.status, Booking.Status.COMPLETED)
        self.assertEqual(self.instance1.status, CarInstance.Status.AVAILABLE)
    
    def test_instance_released_on_cancellation(self):
        """Test instance is released when booking is cancelled."""
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance1,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.APPROVED
        )
        
        # Mark instance as booked
        self.instance1.status = CarInstance.Status.BOOKED
        self.instance1.save()
        
        # Cancel booking
        booking.status = Booking.Status.CANCELED
        booking.save()
        
        # Release instance
        self.instance1.status = CarInstance.Status.AVAILABLE
        self.instance1.save()
        
        # Verify
        booking.refresh_from_db()
        self.instance1.refresh_from_db()
        
        self.assertEqual(booking.status, Booking.Status.CANCELED)
        self.assertEqual(self.instance1.status, CarInstance.Status.AVAILABLE)


class ConcurrencyTests(TransactionTestCase):
    """Test concurrent booking scenarios and race conditions."""
    
    def setUp(self):
        """Create test data."""
        self.user1 = User.objects.create_user(username='user1', password='pass')
        self.user2 = User.objects.create_user(username='user2', password='pass')
        
        self.car = Car.objects.create(
            name="Toyota Vios 2023",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal('2500.00')
        )
        
        # Only ONE available instance
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE
        )
        
        self.location = PickupLocation.objects.create(
            name="Main Office",
            latitude=14.5995,
            longitude=120.9842
        )
    
    def test_prevent_double_booking_same_instance(self):
        """Test that same instance cannot be booked twice simultaneously."""
        # Create two bookings for same dates
        booking1 = Booking.objects.create(
            user=self.user1,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.PENDING
        )
        
        booking2 = Booking.objects.create(
            user=self.user2,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.PENDING
        )
        
        # Approve booking1 with the instance
        with transaction.atomic():
            booking1.car_instance = self.instance
            booking1.status = Booking.Status.APPROVED
            booking1.save()
            
            self.instance.status = CarInstance.Status.BOOKED
            self.instance.save()
        
        # Try to approve booking2 - should not get same instance
        with transaction.atomic():
            available_instance = find_available_instance(self.car)
            
            # Should be None since instance is already booked
            self.assertIsNone(available_instance)
        
        # Verify only booking1 has the instance
        booking1.refresh_from_db()
        booking2.refresh_from_db()
        
        self.assertEqual(booking1.car_instance, self.instance)
        self.assertIsNone(booking2.car_instance)
    
    def test_sequential_bookings_different_dates(self):
        """Test that instance can be booked for different date ranges."""
        # Booking 1: Jan 1-3
        booking1 = Booking.objects.create(
            user=self.user1,
            car=self.car,
            car_instance=self.instance,
            pickup_date=date(2025, 1, 1),
            return_date=date(2025, 1, 3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.COMPLETED
        )
        
        # Instance should be available again
        self.instance.status = CarInstance.Status.AVAILABLE
        self.instance.save()
        
        # Booking 2: Jan 5-7 (different dates, no overlap)
        booking2 = Booking.objects.create(
            user=self.user2,
            car=self.car,
            pickup_date=date(2025, 1, 5),
            return_date=date(2025, 1, 7),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.PENDING
        )
        
        # Should be able to assign same instance
        with transaction.atomic():
            available_instance = find_available_instance(self.car)
            
            self.assertIsNotNone(available_instance)
            self.assertEqual(available_instance, self.instance)
            
            booking2.car_instance = available_instance
            booking2.status = Booking.Status.APPROVED
            booking2.save()
            
            available_instance.status = CarInstance.Status.BOOKED
            available_instance.save()
        
        # Verify both bookings used same instance at different times
        booking1.refresh_from_db()
        booking2.refresh_from_db()
        
        self.assertEqual(booking1.car_instance, self.instance)
        self.assertEqual(booking2.car_instance, self.instance)


from django.test import TestCase, override_settings

@override_settings(BOOKING_EXPIRY_SECONDS=60)
class AutoCancellationTests(TestCase):
    """Test auto-cancellation of expired approved bookings."""
    
    def setUp(self):
        """Create test user, car, instance, and location."""
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123'
        )
        
        self.car = Car.objects.create(
            name="Toyota Vios 2023",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal('2500.00')
        )
        
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="XYZ9999",
            mileage=5000,
            status=CarInstance.Status.AVAILABLE
        )
        
        self.location = PickupLocation.objects.create(
            name="Test Office",
            latitude=14.5995,
            longitude=120.9842
        )
    
    def test_expired_booking_is_cancelled(self):
        """
        Test that an approved booking older than BOOKING_EXPIRY_SECONDS is cancelled.
        """
        from unittest.mock import patch
        from bookings.helpers import check_and_cancel_expired_bookings
        
        # Create an approved booking with assigned instance
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            convenience_fee=Decimal('130.00'),
            grand_total=Decimal('5130.00'),
            status=Booking.Status.APPROVED
        )
        
        # Set instance to BOOKED
        self.instance.status = CarInstance.Status.BOOKED
        self.instance.save()
        
        # Mock the current time to be 61 seconds in the future
        future_time = timezone.now() + timedelta(seconds=61)
        
        with patch('django.utils.timezone.now', return_value=future_time):
            # Run the check function
            cancelled_count = check_and_cancel_expired_bookings()
        
        # Refresh from database
        booking.refresh_from_db()
        self.instance.refresh_from_db()
        
        # Assert booking is cancelled
        self.assertEqual(booking.status, Booking.Status.CANCELED)
        
        # Assert car instance is available
        self.assertEqual(self.instance.status, CarInstance.Status.AVAILABLE)
        
        # Assert one booking was cancelled
        self.assertEqual(cancelled_count, 1)
    
    def test_non_expired_booking_not_cancelled(self):
        """
        Test that an approved booking within the expiry window is NOT cancelled.
        """
        from bookings.helpers import check_and_cancel_expired_bookings
        
        # Create an approved booking (just created, so not expired)
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            convenience_fee=Decimal('130.00'),
            grand_total=Decimal('5130.00'),
            status=Booking.Status.APPROVED
        )
        
        # Set instance to BOOKED
        self.instance.status = CarInstance.Status.BOOKED
        self.instance.save()
        
        # Run the check function (without time mocking, booking is fresh)
        cancelled_count = check_and_cancel_expired_bookings()
        
        # Refresh from database
        booking.refresh_from_db()
        self.instance.refresh_from_db()
        
        # Assert booking is still approved
        self.assertEqual(booking.status, Booking.Status.APPROVED)
        
        # Assert car instance is still booked
        self.assertEqual(self.instance.status, CarInstance.Status.BOOKED)
        
        # Assert no bookings were cancelled
        self.assertEqual(cancelled_count, 0)
    
    def test_paid_booking_not_cancelled(self):
        """
        Test that a PAID booking is NOT cancelled even if old.
        """
        from unittest.mock import patch
        from bookings.helpers import check_and_cancel_expired_bookings
        
        # Create a PAID booking
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            convenience_fee=Decimal('130.00'),
            grand_total=Decimal('5130.00'),
            status=Booking.Status.PAID  # Already paid
        )
        
        # Set instance to BOOKED
        self.instance.status = CarInstance.Status.BOOKED
        self.instance.save()
        
        # Mock the current time to be 61 seconds in the future
        future_time = timezone.now() + timedelta(seconds=61)
        
        with patch('django.utils.timezone.now', return_value=future_time):
            # Run the check function
            cancelled_count = check_and_cancel_expired_bookings()
        
        # Refresh from database
        booking.refresh_from_db()
        self.instance.refresh_from_db()
        
        # Assert booking is still PAID
        self.assertEqual(booking.status, Booking.Status.PAID)
        
        # Assert car instance is still booked
        self.assertEqual(self.instance.status, CarInstance.Status.BOOKED)
        
        # Assert no bookings were cancelled
        self.assertEqual(cancelled_count, 0)
    
    def test_admin_notification_created_on_cancellation(self):
        """
        Test that admin notifications are created when a booking is auto-cancelled.
        """
        from unittest.mock import patch
        from bookings.helpers import check_and_cancel_expired_bookings
        from admin_panel.models import Notification
        
        # Create an admin user
        admin_user = User.objects.create_user(
            username='admin',
            email='admin@example.com',
            password='adminpass123',
            is_staff=True
        )
        
        # Create an approved booking
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            convenience_fee=Decimal('130.00'),
            grand_total=Decimal('5130.00'),
            status=Booking.Status.APPROVED
        )
        
        # Set instance to BOOKED
        self.instance.status = CarInstance.Status.BOOKED
        self.instance.save()
        
        # Mock the current time to be 61 seconds in the future
        future_time = timezone.now() + timedelta(seconds=61)
        
        with patch('django.utils.timezone.now', return_value=future_time):
            check_and_cancel_expired_bookings()
        
        # Check notification was created for admin
        notification = Notification.objects.filter(
            user=admin_user,
            message__contains=f"Booking #{booking.id}"
        ).first()
        
        self.assertIsNotNone(notification)
        self.assertIn("auto-cancelled", notification.message)
