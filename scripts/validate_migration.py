#!/usr/bin/env python
"""
Validates CarInstance migration data integrity.
Run AFTER Phase 3 migrations (0007, 0018, 0008).

Usage:
    python scripts/validate_migration.py
    python scripts/validate_migration.py --settings=config.settings.test

Exit Codes:
    0 - All validation checks passed
    1 - One or more validation checks failed
"""

import os
import sys

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import django

# Setup Django environment
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")

# Allow override via command line
if len(sys.argv) > 1 and sys.argv[1].startswith("--settings="):
    settings_module = sys.argv[1].split("=")[1]
    os.environ["DJANGO_SETTINGS_MODULE"] = settings_module

django.setup()

from django.db.models import Count, Q

from apps.bookings.models import Booking
from apps.rentals.models import Car, CarInstance


def validate_migration():
    """
    Runs comprehensive validation checks on CarInstance migration.
    Returns True if all checks pass, False otherwise.
    """
    print("=" * 70)
    print("CARINSTANCE MIGRATION VALIDATION")
    print("=" * 70)

    all_passed = True

    # ========================================================================
    # TEST 1: Total instances match total quantity
    # ========================================================================
    print("\n[TEST 1] Instance count validation...")
    try:
        total_quantity = sum(car.quantity for car in Car.objects.all())
        total_instances = CarInstance.objects.count()

        if total_quantity == total_instances:
            print(
                f"✅ PASS: {total_instances} instances match {total_quantity} total quantity"
            )
        else:
            print(f"❌ FAIL: {total_instances} instances != {total_quantity} expected")
            all_passed = False
    except Exception as e:
        print(f"❌ ERROR in TEST 1: {e}")
        all_passed = False

    # ========================================================================
    # TEST 2: No duplicate plate numbers
    # ========================================================================
    print("\n[TEST 2] Duplicate plate check...")
    try:
        duplicates = (
            CarInstance.objects.values("plate_number")
            .annotate(count=Count("id"))
            .filter(count__gt=1)
        )

        if duplicates.count() == 0:
            print("✅ PASS: No duplicate plates")
        else:
            print(f"❌ FAIL: {duplicates.count()} duplicate plates:")
            for dup in duplicates:
                print(f"   - {dup['plate_number']} ({dup['count']} times)")
                instances = CarInstance.objects.filter(plate_number=dup["plate_number"])
                for inst in instances:
                    print(f"     → Instance #{inst.id} (Car: {inst.car.name})")
            all_passed = False
    except Exception as e:
        print(f"❌ ERROR in TEST 2: {e}")
        all_passed = False

    # ========================================================================
    # TEST 3: All instances have valid car FK
    # ========================================================================
    print("\n[TEST 3] Orphaned instances check...")
    try:
        orphaned = CarInstance.objects.filter(car__isnull=True).count()

        if orphaned == 0:
            print("✅ PASS: No orphaned instances")
        else:
            print(f"❌ FAIL: {orphaned} instances without car FK")
            all_passed = False
    except Exception as e:
        print(f"❌ ERROR in TEST 3: {e}")
        all_passed = False

    # ========================================================================
    # TEST 4: All bookings have valid car FK (should not break)
    # ========================================================================
    print("\n[TEST 4] Booking integrity check...")
    try:
        broken_bookings = Booking.objects.filter(car__isnull=True).count()

        if broken_bookings == 0:
            print("✅ PASS: All bookings have valid car FK")
        else:
            print(f"❌ FAIL: {broken_bookings} bookings with NULL car FK")
            all_passed = False
    except Exception as e:
        print(f"❌ ERROR in TEST 4: {e}")
        all_passed = False

    # ========================================================================
    # TEST 5: Per-car instance count matches quantity
    # ========================================================================
    print("\n[TEST 5] Per-car quantity validation...")
    try:
        mismatches = []
        for car in Car.objects.all():
            instance_count = car.instances.count()
            if instance_count != car.quantity:
                mismatches.append(
                    {
                        "id": car.id,
                        "car": f"{car.brand} {car.name}",
                        "expected": car.quantity,
                        "actual": instance_count,
                    }
                )

        if not mismatches:
            print("✅ PASS: All cars have correct instance count")
        else:
            print(f"❌ FAIL: {len(mismatches)} cars with mismatched counts:")
            for m in mismatches:
                print(
                    f"   - Car #{m['id']} ({m['car']}): expected {m['expected']}, got {m['actual']}"
                )
            all_passed = False
    except Exception as e:
        print(f"❌ ERROR in TEST 5: {e}")
        all_passed = False

    # ========================================================================
    # TEST 6: All instances have valid status choices
    # ========================================================================
    print("\n[TEST 6] Status validity check...")
    try:
        valid_statuses = [choice[0] for choice in CarInstance.Status.choices]
        invalid_instances = CarInstance.objects.exclude(status__in=valid_statuses)

        if invalid_instances.count() == 0:
            print("✅ PASS: All instances have valid status")
        else:
            print(
                f"❌ FAIL: {invalid_instances.count()} instances with invalid status:"
            )
            for inst in invalid_instances[:5]:  # Show first 5
                print(
                    f"   - Instance #{inst.id} ({inst.plate_number}): '{inst.status}'"
                )
            all_passed = False
    except Exception as e:
        print(f"❌ ERROR in TEST 6: {e}")
        all_passed = False

    # ========================================================================
    # TEST 7: All bookings have car_instance as NULL (initially)
    # ========================================================================
    print("\n[TEST 7] Booking car_instance initialization check...")
    try:
        assigned_bookings = Booking.objects.filter(car_instance__isnull=False).count()
        total_bookings = Booking.objects.count()

        if assigned_bookings == 0:
            print(
                f"✅ PASS: All {total_bookings} bookings have car_instance=NULL (as expected)"
            )
        else:
            print(
                f"⚠️  WARNING: {assigned_bookings} bookings already have assigned instances"
            )
            print(
                "   (This is OK if migrations ran before, but unexpected on first run)"
            )
    except Exception as e:
        print(f"❌ ERROR in TEST 7: {e}")
        all_passed = False

    # ========================================================================
    # TEST 8: Mileage values are within valid range
    # ========================================================================
    print("\n[TEST 8] Mileage range validation...")
    try:
        invalid_mileage = CarInstance.objects.filter(
            Q(mileage__lt=0) | Q(mileage__gt=1_000_000)
        )

        if invalid_mileage.count() == 0:
            print("✅ PASS: All mileage values within valid range (0-1,000,000)")
        else:
            print(f"❌ FAIL: {invalid_mileage.count()} instances with invalid mileage:")
            for inst in invalid_mileage[:5]:
                print(
                    f"   - Instance #{inst.id} ({inst.plate_number}): {inst.mileage} km"
                )
            all_passed = False
    except Exception as e:
        print(f"❌ ERROR in TEST 8: {e}")
        all_passed = False

    # ========================================================================
    # SUMMARY
    # ========================================================================
    print("\n" + "=" * 70)
    if all_passed:
        print("✅ ALL VALIDATION TESTS PASSED")
    else:
        print("❌ SOME VALIDATION TESTS FAILED")
    print("=" * 70)

    # Statistics
    print("\nMigration Statistics:")
    print(f"  - Total Cars:              {Car.objects.count()}")
    print(f"  - Total CarInstances:      {CarInstance.objects.count()}")
    print(f"  - Total Bookings:          {Booking.objects.count()}")
    print(
        f"  - Unassigned Bookings:     {Booking.objects.filter(car_instance__isnull=True).count()}"
    )
    print(
        f"  - Available Instances:     {CarInstance.objects.filter(status=CarInstance.Status.AVAILABLE).count()}"
    )
    print(
        f"  - Maintenance Instances:   {CarInstance.objects.filter(status=CarInstance.Status.MAINTENANCE).count()}"
    )
    print(
        f"  - Booked Instances:        {CarInstance.objects.filter(status=CarInstance.Status.BOOKED).count()}"
    )
    print(
        f"  - In-Use Instances:        {CarInstance.objects.filter(status=CarInstance.Status.IN_USE).count()}"
    )

    print("\n" + "=" * 70)

    return all_passed


if __name__ == "__main__":
    try:
        success = validate_migration()
        sys.exit(0 if success else 1)
    except Exception as e:
        print(f"\n❌ FATAL ERROR: {e}")
        import traceback

        traceback.print_exc()
        sys.exit(1)
