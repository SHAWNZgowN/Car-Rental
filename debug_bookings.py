#!/usr/bin/env python
"""Debug script to check bookings in the database"""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from bookings.models import Booking
from rentals.models import Car

print("=" * 60)
print("CHECKING ALL BOOKINGS WITH STATUS: pending, approved, paid")
print("=" * 60)

bookings = Booking.objects.filter(
    status__in=['pending', 'approved', 'paid']
).select_related('car')

print(f"\nTotal bookings found: {bookings.count()}\n")

for booking in bookings:
    print(f"Booking ID: {booking.id}")
    print(f"  Car ID: {booking.car_id}")
    print(f"  Car Name: {booking.car.name if booking.car else 'N/A'}")
    print(f"  Pickup Date: {booking.pickup_date}")
    print(f"  Return Date: {booking.return_date}")
    print(f"  Status: {booking.status}")
    print("-" * 40)

print("\n" + "=" * 60)
print("CHECKING CARS")
print("=" * 60)

cars = Car.objects.all()
for car in cars:
    print(f"Car ID: {car.id}, Name: {car.name}")
    car_bookings = Booking.objects.filter(
        car=car, 
        status__in=['pending', 'approved', 'paid']
    ).count()
    print(f"  Active bookings: {car_bookings}")
    print("-" * 40)
