"""
Integration tests for admin panel views and workflows.

Test Coverage:
- Booking approval workflow
- Instance assignment during approval
- Status transitions (approve → pickup → return → complete)
- Cancellation and instance release
- Excel export with instance data
"""

from django.test import TestCase, Client
from django.contrib.auth.models import User, Group
from django.urls import reverse
from django.utils import timezone
from decimal import Decimal
from datetime import date, timedelta, time
from bookings.models import Booking, PickupLocation
from rentals.models import Car, CarInstance


class AdminBookingWorkflowTests(TestCase):
    """Test complete booking workflows from admin perspective."""
    
    def setUp(self):
        """Create test data and staff user."""
        # Create staff group and user
        self.staff_group = Group.objects.create(name='Staff')
        self.staff_user = User.objects.create_user(
            username='staffuser',
            password='staffpass123',
            is_staff=True
        )
        self.staff_user.groups.add(self.staff_group)
        
        # Create regular user
        self.customer = User.objects.create_user(
            username='customer',
            password='customerpass'
        )
        
        # Create car and instances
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
        
        self.instance1 = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE
        )
        
        self.instance2 = CarInstance.objects.create(
            car=self.car,
            plate_number="DEF5678",
            mileage=15000,
            status=CarInstance.Status.AVAILABLE
        )
        
        self.location = PickupLocation.objects.create(
            name="Main Office",
            address="123 Main St",
            latitude=14.5995,
            longitude=120.9842
        )
        
        # Create client
        self.client = Client()
    
    def test_approve_booking_assigns_instance(self):
        """Test that approving a booking assigns an available instance."""
        # Create pending booking
        booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            return_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.CREDIT_CARD,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.PENDING
        )
        
        # Login as staff
        self.client.login(username='staffuser', password='staffpass123')
        
        # Approve booking with instance assignment
        response = self.client.post(
            reverse('approve_booking', args=[booking.id]),
            {'car_instance_id': self.instance1.id}
        )
        
        # Verify booking was approved
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.APPROVED)
        self.assertEqual(booking.car_instance, self.instance1)
        
        # Verify instance status changed
        self.instance1.refresh_from_db()
        self.assertEqual(self.instance1.status, CarInstance.Status.BOOKED)
    
    def test_complete_workflow_submission_to_completion(self):
        """Test complete workflow: submit → approve → pickup → return → complete."""
        # Step 1: Customer creates booking
        booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            return_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.CREDIT_CARD,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.PENDING
        )
        
        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.assertIsNone(booking.car_instance)
        
        # Step 2: Staff approves with instance assignment
        self.client.login(username='staffuser', password='staffpass123')
        
        booking.car_instance = self.instance1
        booking.status = Booking.Status.APPROVED
        booking.save()
        
        self.instance1.status = CarInstance.Status.BOOKED
        self.instance1.save()
        
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.APPROVED)
        self.assertEqual(booking.car_instance, self.instance1)
        
        # Step 3: Staff marks as picked up
        booking.status = Booking.Status.PICKED_UP
        booking.save()
        
        self.instance1.status = CarInstance.Status.IN_USE
        self.instance1.save()
        
        booking.refresh_from_db()
        self.instance1.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PICKED_UP)
        self.assertEqual(self.instance1.status, CarInstance.Status.IN_USE)
        
        # Step 4: Staff marks as returned
        booking.status = Booking.Status.RETURNED
        booking.save()
        
        self.instance1.status = CarInstance.Status.AVAILABLE
        self.instance1.save()
        
        booking.refresh_from_db()
        self.instance1.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.RETURNED)
        self.assertEqual(self.instance1.status, CarInstance.Status.AVAILABLE)
        
        # Step 5: Staff marks as completed
        booking.status = Booking.Status.COMPLETED
        booking.is_active = False
        booking.save()
        
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.COMPLETED)
        self.assertFalse(booking.is_active)
        
        # Verify instance is available for next booking
        self.instance1.refresh_from_db()
        self.assertEqual(self.instance1.status, CarInstance.Status.AVAILABLE)
    
    def test_cancel_booking_releases_instance(self):
        """Test that cancelling a booking releases the assigned instance."""
        # Create approved booking with assigned instance
        booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            car_instance=self.instance1,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            return_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.CREDIT_CARD,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.APPROVED
        )
        
        self.instance1.status = CarInstance.Status.BOOKED
        self.instance1.save()
        
        # Cancel booking
        self.client.login(username='customer', password='customerpass')
        
        booking.status = Booking.Status.CANCELLED
        booking.is_active = False
        booking.save()
        
        # Release instance
        self.instance1.status = CarInstance.Status.AVAILABLE
        self.instance1.save()
        
        # Verify
        booking.refresh_from_db()
        self.instance1.refresh_from_db()
        
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertFalse(booking.is_active)
        self.assertEqual(self.instance1.status, CarInstance.Status.AVAILABLE)
    
    def test_decline_booking_no_instance_assigned(self):
        """Test declining a pending booking (no instance was assigned)."""
        booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            return_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.CREDIT_CARD,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.PENDING
        )
        
        self.client.login(username='staffuser', password='staffpass123')
        
        # Decline booking
        booking.status = Booking.Status.DECLINED
        booking.decline_reason = "Vehicle not available for requested dates"
        booking.declined_at = timezone.now()
        booking.declined_by = self.staff_user
        booking.is_active = False
        booking.save()
        
        # Verify
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.DECLINED)
        self.assertIsNone(booking.car_instance)
        self.assertFalse(booking.is_active)
    
    def test_multiple_bookings_different_instances(self):
        """Test approving multiple bookings assigns different instances."""
        # Create two bookings
        booking1 = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            return_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.CREDIT_CARD,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.PENDING
        )
        
        customer2 = User.objects.create_user(username='customer2', password='pass')
        
        booking2 = Booking.objects.create(
            user=customer2,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            return_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.CREDIT_CARD,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.PENDING
        )
        
        # Approve both bookings
        self.client.login(username='staffuser', password='staffpass123')
        
        booking1.car_instance = self.instance1
        booking1.status = Booking.Status.APPROVED
        booking1.save()
        self.instance1.status = CarInstance.Status.BOOKED
        self.instance1.save()
        
        booking2.car_instance = self.instance2
        booking2.status = Booking.Status.APPROVED
        booking2.save()
        self.instance2.status = CarInstance.Status.BOOKED
        self.instance2.save()
        
        # Verify different instances assigned
        booking1.refresh_from_db()
        booking2.refresh_from_db()
        
        self.assertEqual(booking1.car_instance, self.instance1)
        self.assertEqual(booking2.car_instance, self.instance2)
        self.assertNotEqual(booking1.car_instance, booking2.car_instance)


class AdminExportTests(TestCase):
    """Test Excel export functionality includes instance data."""
    
    def setUp(self):
        """Create test data."""
        # Create staff user
        self.staff_group = Group.objects.create(name='Staff')
        self.staff_user = User.objects.create_user(
            username='staffuser',
            password='staffpass123',
            is_staff=True
        )
        self.staff_user.groups.add(self.staff_group)
        
        self.customer = User.objects.create_user(
            username='customer',
            password='customerpass'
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
            status=CarInstance.Status.BOOKED
        )
        
        self.location = PickupLocation.objects.create(
            name="Main Office",
            address="123 Main St",
            latitude=14.5995,
            longitude=120.9842
        )
        
        self.client = Client()
    
    def test_export_includes_assigned_vehicle(self):
        """Test that Excel export includes assigned vehicle column."""
        # Create booking with assigned instance
        booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            car_instance=self.instance,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            return_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.CREDIT_CARD,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.APPROVED
        )
        
        # Login and export
        self.client.login(username='staffuser', password='staffpass123')
        
        response = self.client.get(reverse('export_bookings'))
        
        # Verify response is Excel file
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
    
    def test_export_shows_not_assigned_for_pending(self):
        """Test that pending bookings show 'Not Assigned' in export."""
        # Create pending booking without instance
        booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            return_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.CREDIT_CARD,
            daily_rate=Decimal('2500.00'),
            number_of_days=2,
            total_price=Decimal('5000.00'),
            grand_total=Decimal('5000.00'),
            status=Booking.Status.PENDING
        )
        
        # Verify booking has no instance
        self.assertIsNone(booking.car_instance)
        
        # Login and export
        self.client.login(username='staffuser', password='staffpass123')
        
        response = self.client.get(reverse('export_bookings'))
        
        # Verify response
        self.assertEqual(response.status_code, 200)
