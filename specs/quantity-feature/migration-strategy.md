# Migration Strategy - Quantity Feature

## Overview
This document defines the safe, non-destructive migration strategy for implementing the Car/CarInstance split with full rollback capability.

---

## Migration Philosophy

### Core Principles
1. **Non-destructive** - Never drop data until verified in production
2. **Incremental** - Small, testable steps
3. **Reversible** - Each migration has clear rollback path
4. **Data-preserving** - All existing bookings and cars maintained
5. **Zero-downtime** - Migrations can run on live system

---

## Migration Phases

```
Phase 1: Create CarInstance Model
  ↓
Phase 2: Add car_instance FK to Booking
  ↓
Phase 3: Backfill CarInstance Data
  ↓
Phase 4: Verify Data Integrity
  ↓
Phase 5: Deploy Code Changes
  ↓
Phase 6: Monitor Production (1-2 weeks)
  ↓
Phase 7: Remove Old Fields (Cleanup)
```

---

## Phase 1: Create CarInstance Model

### Migration File: `rentals/migrations/000X_add_carinstance.py`

**Purpose:** Create new table without modifying existing data.

```python
from django.db import migrations, models
import django.db.models.deletion
from django.core.validators import MinValueValidator, MaxValueValidator


class Migration(migrations.Migration):
    dependencies = [
        ('rentals', '0006_car_plate_number_car_quantity_alter_car_status'),  # Adjust based on latest migration
    ]

    operations = [
        migrations.CreateModel(
            name='CarInstance',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('plate_number', models.CharField(
                    max_length=20, 
                    unique=True,
                    help_text='Unique vehicle plate number'
                )),
                ('status', models.CharField(
                    max_length=20,
                    choices=[
                        ('available', 'Available'),
                        ('booked', 'Booked'),
                        ('in_use', 'In Use'),
                        ('maintenance', 'Maintenance'),
                    ],
                    default='available'
                )),
                ('mileage', models.PositiveIntegerField(
                    validators=[MinValueValidator(0), MaxValueValidator(1_000_000)],
                    help_text='Current mileage in kilometers'
                )),
                ('notes', models.TextField(
                    blank=True,
                    help_text='Maintenance notes or other remarks'
                )),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('car', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='instances',
                    to='rentals.car',
                    help_text='The car type this instance belongs to'
                )),
            ],
            options={
                'ordering': ['plate_number'],
                'verbose_name': 'Car Instance',
                'verbose_name_plural': 'Car Instances',
            },
        ),
        
        # Add indexes for performance
        migrations.AddIndex(
            model_name='carinstance',
            index=models.Index(fields=['status'], name='rentals_carins_status_idx'),
        ),
        migrations.AddIndex(
            model_name='carinstance',
            index=models.Index(fields=['car'], name='rentals_carins_car_idx'),
        ),
    ]
```

### Rollback
```bash
python manage.py migrate rentals <previous_migration_number>
```

### Verification
```python
# Check table created
from rentals.models import CarInstance
print(CarInstance.objects.count())  # Should be 0
```

### Risk Level: **🟢 LOW** (no data changes)

---

## Phase 2: Add car_instance FK to Booking

### Migration File: `bookings/migrations/000Y_add_booking_carinstance_fk.py`

**Purpose:** Add nullable foreign key without modifying existing records.

```python
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('bookings', '0017_booking_penalty_amount_booking_penalty_status_and_more'),  # Adjust
        ('rentals', '000X_add_carinstance'),  # Ensure Phase 1 completed
    ]

    operations = [
        migrations.AddField(
            model_name='booking',
            name='car_instance',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='bookings',
                to='rentals.carinstance',
                help_text='Specific vehicle assigned to this booking'
            ),
        ),
        
        # Add index on car_instance_id for fast lookups
        migrations.AddIndex(
            model_name='booking',
            index=models.Index(fields=['car_instance'], name='bookings_boo_car_ins_idx'),
        ),
    ]
```

### Rollback
```bash
python manage.py migrate bookings <previous_migration_number>
```

### Verification
```python
from bookings.models import Booking
# Check column added (all values should be NULL)
print(Booking.objects.filter(car_instance__isnull=True).count())  # Should equal total bookings
```

### Risk Level: **🟢 LOW** (nullable field, no data changes)

---

## Phase 3: Backfill CarInstance Data

### Migration File: `rentals/migrations/000Z_backfill_carinstances.py`

**Purpose:** Create CarInstance records from existing Car data.

```python
from django.db import migrations
from django.db.models import Q


def create_car_instances(apps, schema_editor):
    """
    Forward migration: Create CarInstance records from Car data.
    """
    Car = apps.get_model('rentals', 'Car')
    CarInstance = apps.get_model('rentals', 'CarInstance')
    
    for car in Car.objects.all():
        # Case 1: Car has a specific plate_number (likely quantity=1)
        if car.plate_number:
            CarInstance.objects.create(
                car=car,
                plate_number=car.plate_number,
                status=car.status,  # Copy current status
                mileage=car.mileage,
                notes=f"Migrated from Car #{car.id}"
            )
            print(f"✓ Created instance for {car.brand} {car.name} - {car.plate_number}")
        
        # Case 2: Car has quantity > 1 but no plate_number
        elif car.quantity > 1:
            for i in range(1, car.quantity + 1):
                # Generate unique plate numbers
                plate = f"{car.brand[:3].upper()}-{car.id:04d}-{i:02d}"
                CarInstance.objects.create(
                    car=car,
                    plate_number=plate,
                    status=car.status,
                    mileage=car.mileage,
                    notes=f"Auto-generated during migration (instance {i} of {car.quantity})"
                )
            print(f"✓ Created {car.quantity} instances for {car.brand} {car.name}")
        
        # Case 3: Car has quantity=1 but no plate_number
        else:
            plate = f"{car.brand[:3].upper()}-{car.id:04d}-01"
            CarInstance.objects.create(
                car=car,
                plate_number=plate,
                status=car.status,
                mileage=car.mileage,
                notes=f"Auto-generated during migration"
            )
            print(f"✓ Created instance for {car.brand} {car.name} - {plate}")


def reverse_backfill(apps, schema_editor):
    """
    Reverse migration: Delete all CarInstance records.
    Note: This is safe because car_instance FK uses SET_NULL.
    """
    CarInstance = apps.get_model('rentals', 'CarInstance')
    count = CarInstance.objects.count()
    CarInstance.objects.all().delete()
    print(f"✓ Deleted {count} CarInstance records")


class Migration(migrations.Migration):
    dependencies = [
        ('rentals', '000X_add_carinstance'),
        ('bookings', '000Y_add_booking_carinstance_fk'),
    ]

    operations = [
        migrations.RunPython(create_car_instances, reverse_code=reverse_backfill),
    ]
```

### Plate Number Generation Logic

| Scenario | Action | Example |
|----------|--------|---------|
| `plate_number` exists | Use existing plate | `ABC-1234` |
| `quantity > 1`, no plate | Generate: `{BRAND[:3]}-{CAR_ID}-{INSTANCE_NUM}` | `TOY-0042-01`, `TOY-0042-02` |
| `quantity = 1`, no plate | Generate: `{BRAND[:3]}-{CAR_ID}-01` | `HON-0015-01` |

### Rollback
```bash
python manage.py migrate rentals <previous_migration_number>
```

### Verification
```python
from rentals.models import Car, CarInstance

# Check total instances match total quantity
total_quantity = sum(car.quantity for car in Car.objects.all())
total_instances = CarInstance.objects.count()
assert total_quantity == total_instances, f"Mismatch: {total_quantity} expected, {total_instances} created"

# Check for duplicate plates
duplicate_plates = CarInstance.objects.values('plate_number').annotate(
    count=models.Count('id')
).filter(count__gt=1)
assert duplicate_plates.count() == 0, f"Duplicate plates found: {list(duplicate_plates)}"

# Check all instances have valid car FK
orphaned = CarInstance.objects.filter(car__isnull=True).count()
assert orphaned == 0, f"{orphaned} orphaned instances found"

print("✅ All verification checks passed")
```

### Risk Level: **🟡 MEDIUM** (data creation, test thoroughly)

---

## Phase 4: Verify Data Integrity

### Pre-Deployment Checklist

#### 4.1 Staging Database Verification

```bash
# 1. Backup production database
pg_dump carfusion_db > backup_pre_migration_$(date +%Y%m%d).sql

# 2. Restore to staging
psql carfusion_staging < backup_pre_migration_20251111.sql

# 3. Run migrations on staging
python manage.py migrate rentals 000X
python manage.py migrate bookings 000Y
python manage.py migrate rentals 000Z

# 4. Run verification script (see below)
python scripts/validate_migration.py
```

#### 4.2 Validation Script: `scripts/validate_migration.py`

```python
#!/usr/bin/env python
"""
Validates CarInstance migration data integrity.
Run AFTER Phase 3 migrations on staging.
"""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from rentals.models import Car, CarInstance
from bookings.models import Booking
from django.db.models import Count

def validate_migration():
    print("=" * 60)
    print("CARINSTANCE MIGRATION VALIDATION")
    print("=" * 60)
    
    # Test 1: Total instances match total quantity
    print("\n[TEST 1] Instance count validation...")
    total_quantity = sum(car.quantity for car in Car.objects.all())
    total_instances = CarInstance.objects.count()
    
    if total_quantity == total_instances:
        print(f"✅ PASS: {total_instances} instances match {total_quantity} total quantity")
    else:
        print(f"❌ FAIL: {total_instances} instances != {total_quantity} expected")
        return False
    
    # Test 2: No duplicate plate numbers
    print("\n[TEST 2] Duplicate plate check...")
    duplicates = CarInstance.objects.values('plate_number').annotate(
        count=Count('id')
    ).filter(count__gt=1)
    
    if duplicates.count() == 0:
        print("✅ PASS: No duplicate plates")
    else:
        print(f"❌ FAIL: {duplicates.count()} duplicate plates:")
        for dup in duplicates:
            print(f"   - {dup['plate_number']} ({dup['count']} times)")
        return False
    
    # Test 3: All instances have valid car FK
    print("\n[TEST 3] Orphaned instances check...")
    orphaned = CarInstance.objects.filter(car__isnull=True).count()
    
    if orphaned == 0:
        print("✅ PASS: No orphaned instances")
    else:
        print(f"❌ FAIL: {orphaned} instances without car FK")
        return False
    
    # Test 4: All bookings have valid car FK (should not break)
    print("\n[TEST 4] Booking integrity check...")
    broken_bookings = Booking.objects.filter(car__isnull=True).count()
    
    if broken_bookings == 0:
        print("✅ PASS: All bookings have valid car FK")
    else:
        print(f"❌ FAIL: {broken_bookings} bookings with NULL car FK")
        return False
    
    # Test 5: Per-car instance count matches quantity
    print("\n[TEST 5] Per-car quantity validation...")
    mismatches = []
    for car in Car.objects.all():
        instance_count = car.instances.count()
        if instance_count != car.quantity:
            mismatches.append({
                'car': f"{car.brand} {car.name}",
                'expected': car.quantity,
                'actual': instance_count
            })
    
    if not mismatches:
        print("✅ PASS: All cars have correct instance count")
    else:
        print(f"❌ FAIL: {len(mismatches)} cars with mismatched counts:")
        for m in mismatches:
            print(f"   - {m['car']}: expected {m['expected']}, got {m['actual']}")
        return False
    
    # Summary
    print("\n" + "=" * 60)
    print("✅ ALL VALIDATION TESTS PASSED")
    print("=" * 60)
    print(f"\nSummary:")
    print(f"  - Total Cars: {Car.objects.count()}")
    print(f"  - Total Instances: {CarInstance.objects.count()}")
    print(f"  - Total Bookings: {Booking.objects.count()}")
    print(f"  - Unassigned Bookings: {Booking.objects.filter(car_instance__isnull=True).count()}")
    
    return True

if __name__ == '__main__':
    success = validate_migration()
    exit(0 if success else 1)
```

#### 4.3 Manual Spot Checks

```python
# Check random car instances
from rentals.models import Car, CarInstance

car = Car.objects.first()
print(f"{car.brand} {car.name}")
print(f"  Quantity: {car.quantity}")
print(f"  Instances: {car.instances.count()}")
for inst in car.instances.all():
    print(f"    - {inst.plate_number} ({inst.status})")

# Check bookings still work
from bookings.models import Booking
booking = Booking.objects.first()
print(f"Booking #{booking.id}")
print(f"  Car: {booking.car}")
print(f"  Instance: {booking.car_instance}")  # Should be None initially
```

### Risk Level: **🟢 LOW** (read-only validation)

---

## Phase 5: Deploy Code Changes

### Deployment Steps

1. **Merge feature branch**
   ```bash
   git checkout main
   git merge quantity-feature
   ```

2. **Run migrations on production**
   ```bash
   # Backup first!
   pg_dump carfusion_db > backup_before_deploy_$(date +%Y%m%d_%H%M%S).sql
   
   # Apply migrations
   python manage.py migrate rentals
   python manage.py migrate bookings
   ```

3. **Restart application**
   ```bash
   # Depends on your deployment (Gunicorn, systemd, etc.)
   sudo systemctl restart carfusion
   ```

4. **Immediate verification**
   ```bash
   python scripts/validate_migration.py
   ```

5. **Monitor logs**
   ```bash
   tail -f /var/log/carfusion/error.log
   ```

### Risk Level: **🟡 MEDIUM** (production deployment)

---

## Phase 6: Monitor Production

### Monitoring Period: **1-2 weeks**

#### What to Monitor

1. **Error logs**
   - Watch for AttributeError on `car_instance`
   - Watch for IntegrityError on assignments
   - Watch for NoneType errors

2. **Database queries**
   - Monitor query performance
   - Check for N+1 queries
   - Verify index usage

3. **Business metrics**
   - Booking approval success rate
   - Instance assignment success rate
   - Availability calculation accuracy

4. **Admin feedback**
   - Can staff assign vehicles correctly?
   - Are plates visible in admin panel?
   - Any UI/UX issues?

#### Monitoring Queries

```python
# Check for unassigned approved/paid bookings (should be rare)
from bookings.models import Booking

unassigned_critical = Booking.objects.filter(
    status__in=[Booking.Status.APPROVED, Booking.Status.PAID],
    car_instance__isnull=True
)
print(f"Unassigned approved/paid bookings: {unassigned_critical.count()}")

# Check instance utilization
from rentals.models import CarInstance

total = CarInstance.objects.count()
available = CarInstance.objects.filter(status=CarInstance.Status.AVAILABLE).count()
print(f"Fleet utilization: {((total - available) / total * 100):.1f}%")

# Check for status anomalies
booked_no_booking = CarInstance.objects.filter(
    status=CarInstance.Status.BOOKED,
    bookings__isnull=True
)
print(f"Booked instances without bookings: {booked_no_booking.count()}")
```

### Risk Level: **🟢 LOW** (observation only)

---

## Phase 7: Field Cleanup (OPTIONAL - After verification)

### Migration File: `rentals/migrations/000AA_remove_car_instance_fields.py`

**⚠️ WARNING: This is a DESTRUCTIVE migration. Only run after 1-2 weeks of stable production.**

```python
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('rentals', '000Z_backfill_carinstances'),
    ]

    operations = [
        # Remove old instance-level fields from Car model
        migrations.RemoveField(
            model_name='car',
            name='plate_number',
        ),
        migrations.RemoveField(
            model_name='car',
            name='mileage',
        ),
        # Note: You may want to keep 'status' for type-level availability
        # or repurpose it. If removing:
        # migrations.RemoveField(
        #     model_name='car',
        #     name='status',
        # ),
    ]
```

### Rollback Strategy

**Cannot easily rollback after data deleted.** Must restore from backup.

### Pre-Cleanup Checklist

- [ ] ✅ Production stable for 2+ weeks
- [ ] ✅ No code references `Car.plate_number`
- [ ] ✅ No templates reference `car.plate_number`
- [ ] ✅ All bookings using `car_instance` correctly
- [ ] ✅ Final backup taken
- [ ] ✅ Rollback plan documented

### Risk Level: **🔴 HIGH** (irreversible data deletion)

---

## Rollback Scenarios

### Scenario 1: Rollback Before Phase 3

**Easy** - Just reverse migrations:
```bash
python manage.py migrate rentals <before_000X>
python manage.py migrate bookings <before_000Y>
```

No data loss.

### Scenario 2: Rollback After Phase 3

**Medium** - Reverse migration will delete CarInstance records:
```bash
python manage.py migrate rentals <before_000Z>
```

This is safe because:
- `car_instance` FK uses `SET_NULL`
- Bookings preserved
- Can re-run migration later

### Scenario 3: Rollback After Phase 7 (Field Cleanup)

**Hard** - Must restore from backup:
```bash
# Stop application
sudo systemctl stop carfusion

# Restore database
psql carfusion_db < backup_before_cleanup_20251125.sql

# Reverse migrations
python manage.py migrate rentals <before_000AA>

# Restart
sudo systemctl start carfusion
```

---

## Testing Strategy

### Unit Tests (Before Deployment)

```python
# tests/test_car_instance.py

from django.test import TestCase
from rentals.models import Car, CarInstance

class CarInstanceCreationTest(TestCase):
    def test_create_instance(self):
        car = Car.objects.create(
            name="Vios",
            brand="toyota",
            quantity=1,
            # ... other fields
        )
        instance = CarInstance.objects.create(
            car=car,
            plate_number="ABC-1234",
            mileage=15000
        )
        self.assertEqual(instance.status, CarInstance.Status.AVAILABLE)
        self.assertEqual(car.instances.count(), 1)
```

### Integration Tests

```python
# tests/test_booking_assignment.py

from django.test import TestCase
from bookings.helpers import assign_car_instance_to_booking
from bookings.models import Booking
from rentals.models import Car, CarInstance

class BookingAssignmentTest(TestCase):
    def test_assign_instance_to_booking(self):
        car = Car.objects.create(...)
        instance = CarInstance.objects.create(car=car, plate_number="XYZ-9999", mileage=10000)
        booking = Booking.objects.create(car=car, ...)
        
        success, message = assign_car_instance_to_booking(booking)
        
        self.assertTrue(success)
        booking.refresh_from_db()
        self.assertEqual(booking.car_instance, instance)
        instance.refresh_from_db()
        self.assertEqual(instance.status, CarInstance.Status.BOOKED)
```

### Manual Testing Checklist

- [ ] Create new booking → verify `car_instance = NULL`
- [ ] Approve booking → verify instance assigned
- [ ] Cancel booking → verify instance freed
- [ ] Complete rental → verify status = AVAILABLE
- [ ] Send to maintenance → verify status = MAINTENANCE
- [ ] Check admin panel instance list
- [ ] Export bookings → verify plates included
- [ ] Check public listing → verify plates hidden

---

## Emergency Procedures

### Issue: Migration Fails Mid-Run

```bash
# Check migration status
python manage.py showmigrations

# If partially applied:
# 1. Fix the issue in migration file
# 2. Fake-apply to mark as done (if safe)
python manage.py migrate --fake rentals 000X

# OR rollback and retry
python manage.py migrate rentals <previous>
```

### Issue: Duplicate Plate Numbers After Backfill

```python
# Find duplicates
from django.db.models import Count
from rentals.models import CarInstance

duplicates = CarInstance.objects.values('plate_number').annotate(
    count=Count('id')
).filter(count__gt=1)

# Fix manually
for dup in duplicates:
    instances = CarInstance.objects.filter(plate_number=dup['plate_number'])
    for i, inst in enumerate(instances[1:], start=2):
        inst.plate_number = f"{inst.plate_number}-FIX{i}"
        inst.save()
```

### Issue: Performance Degradation

```sql
-- Check for missing indexes
SELECT * FROM pg_indexes WHERE tablename IN ('rentals_carinstance', 'bookings_booking');

-- Manually add index if missing
CREATE INDEX rentals_carinstance_status_idx ON rentals_carinstance(status);
CREATE INDEX rentals_carinstance_car_idx ON rentals_carinstance(car_id);
```

---

## Success Criteria

### Phase 3 Success
- ✅ `CarInstance.count() == sum(Car.quantity)`
- ✅ No duplicate plates
- ✅ All instances have valid car FK

### Phase 5 Success
- ✅ Migrations applied without errors
- ✅ Application starts without errors
- ✅ Validation script passes
- ✅ Admin can view instances

### Phase 6 Success
- ✅ No errors in logs for 2 weeks
- ✅ All bookings assigned correctly
- ✅ Staff reports no issues
- ✅ Performance acceptable

---

## Timeline Estimate

| Phase | Duration | Blocking |
|-------|----------|----------|
| 1. Create CarInstance | 1 hour | Yes (for Phase 2) |
| 2. Add FK to Booking | 30 min | Yes (for Phase 3) |
| 3. Backfill Data | 2 hours | Yes (for Phase 4) |
| 4. Verify Integrity | 1 hour | Yes (for Phase 5) |
| 5. Deploy Code | 1 hour | Yes (for Phase 6) |
| 6. Monitor | 1-2 weeks | No (ongoing) |
| 7. Field Cleanup | 30 min | No (optional) |

**Total active work:** ~6 hours
**Total calendar time:** 2-3 weeks (including monitoring)

---

## Contacts & Resources

- **Migration issues:** DevOps team
- **Data validation:** Database admin
- **Business logic:** Product owner
- **Rollback decision:** Technical lead

---

## Appendix: SQL for Manual Verification

```sql
-- Total instances per car
SELECT 
    c.id,
    c.brand,
    c.name,
    c.quantity,
    COUNT(ci.id) as instance_count
FROM rentals_car c
LEFT JOIN rentals_carinstance ci ON c.id = ci.car_id
GROUP BY c.id, c.brand, c.name, c.quantity
HAVING COUNT(ci.id) != c.quantity;

-- Duplicate plates
SELECT 
    plate_number,
    COUNT(*) as count
FROM rentals_carinstance
GROUP BY plate_number
HAVING COUNT(*) > 1;

-- Orphaned instances
SELECT * FROM rentals_carinstance
WHERE car_id NOT IN (SELECT id FROM rentals_car);

-- Bookings with broken car FK
SELECT * FROM bookings_booking
WHERE car_id NOT IN (SELECT id FROM rentals_car);
```

---

## Conclusion

This migration strategy provides:
- ✅ Safe, incremental deployment
- ✅ Full rollback capability
- ✅ Data integrity verification
- ✅ Production monitoring plan
- ✅ Emergency procedures

**Recommendation:** Proceed with Phase 1-3 on staging first. Test thoroughly before production deployment.
