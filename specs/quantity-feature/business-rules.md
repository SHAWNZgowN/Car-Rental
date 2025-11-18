# Business Rules Specification - Quantity Feature

## Overview
This document defines the business logic, availability calculations, assignment policies, and operational rules for the Car/CarInstance system.

---

## 1. Availability Calculation

### 1.1 Definition
**Available Count** = Total usable instances - Blocked instances

### 1.2 Calculation Logic

```python
def get_available_count_for_dates(car, pickup_date, return_date, exclude_booking_pk=None):
    """
    Returns the number of car instances available for the given date range.
    """
    # Step 1: Count total usable instances (exclude MAINTENANCE)
    total_instances = CarInstance.objects.filter(
        car=car,
    ).exclude(
        status=CarInstance.Status.MAINTENANCE
    ).count()
    
    # Step 2: Count instances blocked by overlapping bookings
    overlapping_bookings = Booking.objects.filter(
        car=car,
        status__in=[Booking.Status.APPROVED, Booking.Status.PAID, Booking.Status.PENDING],
        pickup_date__lt=return_date,  # Booking starts before requested return
        return_date__gt=pickup_date   # Booking ends after requested pickup
    )
    
    # Step 3: Exclude current booking (for edit scenarios)
    if exclude_booking_pk:
        overlapping_bookings = overlapping_bookings.exclude(pk=exclude_booking_pk)
    
    blocked_count = overlapping_bookings.count()
    
    # Step 4: Return available count (never negative)
    return max(0, total_instances - blocked_count)
```

### 1.3 Exclusion Criteria

#### Exclude from Available Pool:
- ❌ Instances with `status=MAINTENANCE`
- ❌ Instances assigned to APPROVED bookings (overlapping dates)
- ❌ Instances assigned to PAID bookings (overlapping dates)
- ❌ Instances assigned to PENDING bookings (overlapping dates)

#### Include in Available Pool:
- ✅ Instances with `status=AVAILABLE`
- ✅ Instances with `status=BOOKED` but NO overlapping bookings
- ✅ Instances assigned to COMPLETED bookings (past dates)
- ✅ Instances assigned to CANCELED bookings
- ✅ Instances assigned to DECLINED bookings

### 1.4 Date Overlap Logic

Two bookings overlap if:
```python
booking1.pickup_date < booking2.return_date AND
booking1.return_date > booking2.pickup_date
```

#### Examples:

| Existing Booking | New Request | Overlaps? |
|-----------------|-------------|-----------|
| Jan 1 - Jan 5 | Jan 3 - Jan 7 | ✅ YES |
| Jan 1 - Jan 5 | Jan 5 - Jan 10 | ✅ YES (same-day return/pickup) |
| Jan 1 - Jan 5 | Jan 6 - Jan 10 | ❌ NO |
| Jan 1 - Jan 5 | Dec 20 - Dec 31 | ❌ NO |

---

## 2. Assignment Policy

### 2.1 Assignment Timing

| Booking Status | car_instance | Action |
|---------------|--------------|--------|
| **PENDING** | NULL | ❌ Not assigned yet |
| **APPROVED** | Assigned | ✅ Assign on approval |
| **PAID** | Assigned | ✅ Assign on payment (if not already assigned) |
| **IN_USE** | Assigned | ✅ Already assigned (rental started) |
| **COMPLETED** | Assigned | ✅ Remains assigned (historical record) |
| **CANCELED** | NULL | ❌ Clear assignment |
| **DECLINED** | NULL | ❌ Clear assignment |

### 2.2 Assignment Algorithm

**Priority: Lowest Mileage First**

```python
@transaction.atomic
def assign_car_instance_to_booking(booking):
    """
    Assigns an available CarInstance to a booking.
    Uses lowest mileage as selection criteria.
    Returns (success: bool, message: str)
    """
    # Step 1: Lock available instances (prevent race conditions)
    available_instance = CarInstance.objects.filter(
        car=booking.car,
        status=CarInstance.Status.AVAILABLE
    ).select_for_update().order_by('mileage').first()
    
    # Step 2: Check availability
    if not available_instance:
        return False, "No available car instance found for this car type."
    
    # Step 3: Assign instance and update statuses
    booking.car_instance = available_instance
    available_instance.status = CarInstance.Status.BOOKED
    
    # Step 4: Save atomically
    booking.save(update_fields=['car_instance'])
    available_instance.save(update_fields=['status'])
    
    return True, f"Assigned instance {available_instance.plate_number}"
```

### 2.3 Selection Criteria Priority

1. **Status** - Must be `AVAILABLE`
2. **Mileage** - Lowest first (wear distribution)
3. **First Available** - If tied, use database order

### 2.4 Concurrency Protection

**Use `select_for_update()`** to prevent race conditions:

```python
# ❌ WRONG - Race condition possible
instance = CarInstance.objects.filter(status='available').first()
instance.status = 'booked'
instance.save()

# ✅ CORRECT - Row-level lock prevents concurrent assignment
instance = CarInstance.objects.filter(
    status='available'
).select_for_update().first()
instance.status = 'booked'
instance.save()
```

---

## 3. Status Transition Rules

### 3.1 CarInstance Status Lifecycle

```
                  ┌─────────────┐
         ┌───────▶│  AVAILABLE  │◀──────┐
         │        └──────┬──────┘       │
         │               │              │
         │               │ (on approve) │
         │               ▼              │
         │        ┌─────────────┐       │
         │   ┌───│   BOOKED    │       │ (on complete/cancel)
         │   │   └──────┬──────┘       │
         │   │          │              │
         │   │          │ (on pickup)  │
         │   │          ▼              │
         │   │   ┌─────────────┐       │
         │   │   │   IN_USE    │───────┘
         │   │   └─────────────┘
         │   │
         │   │ (send to maintenance)
         │   │
         │   │   ┌─────────────┐
         └───┴──▶│ MAINTENANCE │
                 └─────────────┘
```

### 3.2 Status Transition Table

| From | To | Trigger | Action Required |
|------|----|---------|--------------------|
| AVAILABLE | BOOKED | Booking approved/paid | Assign to booking |
| AVAILABLE | MAINTENANCE | Admin action | Mark for service |
| BOOKED | IN_USE | Rental started (pickup) | Customer receives vehicle |
| BOOKED | AVAILABLE | Booking canceled/declined | Free instance |
| IN_USE | AVAILABLE | Rental completed (no issues) | Vehicle returned |
| IN_USE | MAINTENANCE | Rental completed (needs service) | Send for service |
| MAINTENANCE | AVAILABLE | Maintenance completed | Admin action |

### 3.3 Invalid Transitions

| From | To | Reason |
|------|----|---------------------------------|
| IN_USE | BOOKED | Cannot book vehicle in active use |
| MAINTENANCE | BOOKED | Must return to AVAILABLE first |
| MAINTENANCE | IN_USE | Must return to AVAILABLE first |

---

## 4. Booking Submission Rules

### 4.1 Validation Checklist

Before creating a booking, validate:

1. ✅ **Date validity**
   - `pickup_date` < `return_date`
   - `pickup_date` >= today
   - `number_of_days` >= 1

2. ✅ **Car availability**
   - `get_available_count_for_dates() > 0`
   - If count = 0 → Show error: "No cars available for selected dates"

3. ✅ **Driver availability** (if `with_driver=True`)
   - `car.driver_available == True`
   - Check concurrent driver bookings < `car.max_driver_bookings`

4. ✅ **Payment method** (if online payment)
   - Valid payment method configured

### 4.2 Booking Creation Flow

```python
# Step 1: Check availability (in booking_step_1 view)
available_count = car.get_available_count_for_dates(pickup_date, return_date)
if available_count <= 0:
    messages.error(request, "No cars available for the selected dates.")
    return redirect('car_list')

# Step 2: Validate driver (if applicable)
if with_driver:
    overlapping_driver_bookings = check_driver_availability(...)
    if overlapping_driver_bookings >= car.max_driver_bookings:
        messages.error(request, "No driver available for the selected dates.")
        return redirect('car_list')

# Step 3: Create booking (in submit_booking view)
booking = Booking.objects.create(
    car=car,
    car_instance=None,  # ← NOT ASSIGNED YET
    status=Booking.Status.PENDING,
    # ... other fields ...
)

# Step 4: Instance assignment happens later (on approval/payment)
```

---

## 5. Approval & Payment Flow

### 5.1 Approval Process

```python
@transaction.atomic
def approve_booking(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    
    # Assign instance
    success, message = assign_car_instance_to_booking(booking)
    if not success:
        return HttpResponse(f"Assignment failed: {message}", status=400)
    
    # Update booking status
    booking.status = Booking.Status.APPROVED
    booking.save(update_fields=['status'])
    
    messages.success(request, f"Booking approved and assigned: {message}")
    return redirect('booking_detail', pk=booking.pk)
```

### 5.2 Payment Success Handling

```python
def payment_success(request):
    booking = get_object_or_404(Booking, payment__payment_intent_id=intent_id)
    
    # Assign instance if not already assigned
    if booking.car_instance is None:
        success, message = assign_car_instance_to_booking(booking)
        if not success:
            logger.error(f"Failed to assign instance to paid booking {booking.id}")
            # Handle gracefully - notify admin
    
    # Update booking status
    booking.status = Booking.Status.PAID
    booking.save(update_fields=['status'])
```

---

## 6. Rental Lifecycle Rules

### 6.1 Start Rental

```python
def start_rental(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    
    # Validation
    if not booking.car_instance:
        return HttpResponse("No car instance assigned.", status=400)
    
    # Update statuses
    booking.car_instance.status = CarInstance.Status.IN_USE
    booking.car_instance.save(update_fields=['status'])
    
    booking.status = Booking.Status.PAID  # Or IN_PROGRESS if you add this status
    booking.save(update_fields=['status'])
```

### 6.2 Complete Rental

```python
def complete_rental(request, pk, action):
    booking = get_object_or_404(Booking, pk=pk)
    
    if action == 'ok':
        # Vehicle returned in good condition
        booking.car_instance.status = CarInstance.Status.AVAILABLE
    elif action == 'maintenance':
        # Vehicle needs service
        booking.car_instance.status = CarInstance.Status.MAINTENANCE
    
    booking.car_instance.save(update_fields=['status'])
    
    booking.status = Booking.Status.COMPLETED
    booking.save(update_fields=['status'])
```

### 6.3 Cancel Booking

```python
def cancel_booking(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    
    # Free assigned instance (if any)
    if booking.car_instance:
        booking.car_instance.status = CarInstance.Status.AVAILABLE
        booking.car_instance.save(update_fields=['status'])
        booking.car_instance = None
    
    booking.status = Booking.Status.CANCELED
    booking.save(update_fields=['status', 'car_instance'])
```

### 6.4 Decline Booking

```python
def decline_booking(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    
    # Free assigned instance (if any)
    if booking.car_instance:
        booking.car_instance.status = CarInstance.Status.AVAILABLE
        booking.car_instance.save(update_fields=['status'])
        booking.car_instance = None
    
    booking.status = Booking.Status.DECLINED
    booking.decline_reason = request.POST.get('reason')
    booking.declined_by = request.user
    booking.declined_at = timezone.now()
    booking.save(update_fields=['status', 'car_instance', 'decline_reason', 'declined_by', 'declined_at'])
```

---

## 7. Admin Operations

### 7.1 Change Car Instance Status (Admin Panel)

```python
def change_car_instance_status(request, pk):
    """
    Toggles instance status between AVAILABLE and MAINTENANCE.
    NOTE: This now operates on CarInstance PK, not Car PK.
    """
    instance = get_object_or_404(CarInstance, pk=pk)
    
    if instance.status == CarInstance.Status.AVAILABLE:
        instance.status = CarInstance.Status.MAINTENANCE
    elif instance.status == CarInstance.Status.MAINTENANCE:
        instance.status = CarInstance.Status.AVAILABLE
    else:
        return HttpResponse("Cannot change status of booked/in-use vehicle", status=400)
    
    instance.save(update_fields=['status'])
    return HttpResponse(status=200)
```

### 7.2 Bulk Status Change Rules

- Cannot set status to BOOKED manually (only via booking assignment)
- Cannot set status to IN_USE manually (only via start_rental)
- Can toggle between AVAILABLE ↔ MAINTENANCE
- Warn admin if changing status of assigned instance

---

## 8. Driver Service Rules

### 8.1 Driver Availability Check

**Separate from vehicle availability** - drivers are limited per car type.

```python
def check_driver_availability(car, pickup_date, return_date, exclude_booking_pk=None):
    """
    Returns number of available driver slots for given dates.
    """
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
```

### 8.2 Driver Fee Calculation

**Already implemented in Booking.save()** - weekday vs weekend rates.

**Note:** Driver availability is independent of vehicle instance availability.

---

## 9. Reporting & Analytics

### 9.1 Availability Metrics

**Per Car Type:**
- Total instances: `car.instances.count()`
- Available now: `car.instances.filter(status=AVAILABLE).count()`
- In maintenance: `car.instances.filter(status=MAINTENANCE).count()`
- In use: `car.instances.filter(status=IN_USE).count()`
- Booked: `car.instances.filter(status=BOOKED).count()`

**System-wide:**
```python
total_fleet = CarInstance.objects.count()
available_fleet = CarInstance.objects.filter(status=CarInstance.Status.AVAILABLE).count()
utilization_rate = ((total_fleet - available_fleet) / total_fleet) * 100
```

### 9.2 Booking Assignment Status

**Query bookings without assigned instances:**
```python
unassigned_approved = Booking.objects.filter(
    status__in=[Booking.Status.APPROVED, Booking.Status.PAID],
    car_instance__isnull=True
)
```

This should ideally be **zero** - all approved/paid bookings should have instances.

---

## 10. Edge Cases & Error Handling

### 10.1 No Instances Available at Approval

**Scenario:** Booking approved, but all instances taken by other bookings.

**Solution:**
```python
success, message = assign_car_instance_to_booking(booking)
if not success:
    # Option 1: Fail approval
    return HttpResponse("Cannot approve - no vehicles available", status=400)
    
    # Option 2: Keep as PENDING, notify admin
    send_notification_to_admin(booking, "No instances available for approval")
```

### 10.2 Instance Deleted While Assigned

**Scenario:** Admin deletes CarInstance record still assigned to booking.

**Protection:** Use `on_delete=SET_NULL` on Booking.car_instance FK.

**Result:** Booking preserved, car_instance set to NULL.

### 10.3 Concurrent Assignment Race Condition

**Scenario:** Two staff approve different bookings for same car type simultaneously.

**Protection:** Use `select_for_update()` in assignment logic (see Section 2.2).

### 10.4 Overlapping Dates with Partial Days

**Policy:** Use date-level comparison (ignore times for vehicle availability).

Example:
- Booking A: Jan 1 10:00 AM - Jan 5 2:00 PM
- Booking B: Jan 5 3:00 PM - Jan 10 5:00 PM

**Decision:** These overlap (same return/pickup date = Jan 5).

**Rationale:** Vehicle needs cleaning/inspection between rentals.

---

## 11. Performance Considerations

### 11.1 Query Optimization

**Always use:**
```python
# ✅ GOOD - Eager loading
bookings = Booking.objects.select_related('car', 'car_instance').all()

# ✅ GOOD - Prefetch instances
cars = Car.objects.prefetch_related('instances').all()

# ❌ BAD - N+1 queries
for booking in Booking.objects.all():
    print(booking.car.name)  # Hits DB every iteration
    print(booking.car_instance.plate_number)  # Hits DB every iteration
```

### 11.2 Index Usage

**Queries that benefit from indexes:**
- `CarInstance.objects.filter(status=X)` → Uses status index
- `CarInstance.objects.filter(car_id=Y)` → Uses car_id index
- `Booking.objects.filter(car_instance_id=Z)` → Uses FK index (automatic)

---

## 12. Validation Summary

### Pre-Booking Validation
1. ✅ Date range valid
2. ✅ Car type available (count > 0)
3. ✅ Driver available (if requested)

### Pre-Approval Validation
1. ✅ Booking exists and is PENDING
2. ✅ At least one instance available for assignment

### Pre-Assignment Validation
1. ✅ Instance is AVAILABLE
2. ✅ No other booking assigned to same instance for overlapping dates

### Pre-Completion Validation
1. ✅ Booking has assigned instance
2. ✅ Instance is IN_USE

---

## 13. Business Rule Change Log

| Date | Rule | Change |
|------|------|--------|
| 2025-11-11 | Initial | Created specification |

---

## Next Steps

1. Review and approve business rules
2. Proceed to `migration-strategy.md` for implementation details
3. Implement core logic in Section 3 (helpers.py, models.py)
