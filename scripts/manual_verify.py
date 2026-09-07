"""
Manual verification of migration data - run in Django shell
"""
import os
import sys

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Use production database (default settings)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')

import django
django.setup()

from apps.rentals.models import Car, CarInstance
from apps.bookings.models import Booking
from datetime import date, timedelta

print("\n" + "=" * 70)
print("MANUAL DATA VERIFICATION")
print("=" * 70)

# Show all cars with their instances
print("\n📋 Cars and their Instances:")
print("-" * 70)
for car in Car.objects.all():
    print(f"\n🚗 {car.brand} {car.name}")
    print(f"   Quantity: {car.quantity}")
    print(f"   Instances ({car.instances.count()}):")
    for inst in car.instances.all():
        print(f"      • {inst.plate_number} | Status: {inst.status} | {inst.mileage:,} km")

# Test availability calculation
print("\n" + "=" * 70)
print("📊 Availability Calculation Test")
print("=" * 70)
test_car = Car.objects.first()
if test_car:
    pickup = date.today() + timedelta(days=1)
    return_date = pickup + timedelta(days=3)
    
    available = test_car.get_available_count_for_dates(pickup, return_date)
    total = test_car.instances.count()
    
    print(f"\nCar: {test_car.brand} {test_car.name}")
    print(f"Total instances: {total}")
    print(f"Available for {pickup} to {return_date}: {available}")
    print(f"Instance count: {test_car.instance_count()}")
    print(f"Available instance count: {test_car.available_instance_count()}")

print("\n" + "=" * 70)
print("✅ MANUAL VERIFICATION COMPLETE")
print("=" * 70)
