# Refined Implementation Plan: Strategy 3 - Hybrid Advance Booking with Grace Period Negotiation

## Goal Description

Integrate a hybrid advance booking system that allows customers to book vehicles that are currently in use, with a grace period mechanism that notifies active renters of advance booking requests. This strategy balances automation with flexibility, using a "Pending Confirmation" status to manage the transition between active and future rentals.

**Refinement Note**: This plan has been refined to explicitly address database concurrency (preventing double-booking of future slots), integrate seamlessly with the existing `helpers.py` logic, and patch `Profile.can_book` restrictions that would otherwise block legitimate advance bookings.

---

## User Review Required

> [!IMPORTANT]
> **New Booking Status Added**: `PENDING_CONFIRMATION`
>
> This intermediate status indicates an advance booking that is waiting for the grace period (24-48 hours) to expire or for the active renter to confirm their return date.

> [!WARNING]
> **Strict "Future Slot" Locking**
>
> - Advance bookings will **lock a specific `CarInstance` via a new foreign key (`blocks_car_instance`)** but will **NOT** change the instance's status to `BOOKED` immediately (as it is currently `IN_USE`).
> - The `CarInstance` status will only update to `BOOKED` once the current active rental ends and the advance booking is confirmed/approved.

> [!CAUTION]
> **Extension Logic Change**
>
> - **Current Behavior**: Extensions are allowed if no future bookings exist.
> - **New Behavior**: Extensions will be **strictly blocked** if an advance booking exists on the *same specific car instance* for the requested dates.
> - **Mitigation**: The system will auto-suggest alternative vehicles if an extension is blocked.

---

## Proposed Changes

### 1. Core Models Layer

#### [MODIFY] [Booking](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/models.py)

**Changes to Status Choices** (Lines 9-17):

- Add: `PENDING_CONFIRMATION = "pending_confirmation", "Pending Confirmation"`

**New Fields**:

```python
# Advance Booking Specifics
is_advance_booking = models.BooleanField(default=False, help_text="True if this booking was made while the vehicle was in use")
blocks_car_instance = models.ForeignKey(
    CarInstance, 
    null=True, 
    blank=True, 
    related_name='blocked_by_bookings', 
    on_delete=models.SET_NULL,
    help_text="Specific instance reserved for this advance booking (does not change instance status)"
)
grace_period_expires = models.DateTimeField(null=True, blank=True, help_text="Auto-transition deadline")
notification_sent_to_active_renter = models.BooleanField(default=False)
conflicting_with_active_booking = models.ForeignKey(
    'self', 
    null=True, 
    blank=True, 
    on_delete=models.SET_NULL, 
    related_name='advance_requests',
    help_text="The active rental that this advance booking is waiting on"
)
```

**Modified Methods**:

- `can_extend()`: Update to check `blocks_car_instance` of other bookings.

```python
def can_extend(self):
    # ... existing statuses active check ...
    
    # NEW: Check for specific advance bookings blocking THIS instance
    blocking_advance_booking = Booking.objects.filter(
        blocks_car_instance=self.car_instance,
        pickup_date__lte=self.return_date + timedelta(days=30), # Check next 30 days
        status__in=[Booking.Status.PENDING_CONFIRMATION, Booking.Status.PENDING, Booking.Status.APPROVED]
    ).exists()
    
    if blocking_advance_booking:
        return False
        
    # ... strict future booking check ...
```

---

#### [MODIFY] [Car](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/rentals/models.py)

**Modified Method**: `get_available_count_for_dates`

- **Current**: Checks overlapping bookings.
- **Refinement**: Must now also count `PENDING_CONFIRMATION` bookings as "blocking" a slot.
- **Refinement**: Must also count bookings that have `blocks_car_instance` set, even if their status isn't standard "blocking".

**New Method**: `get_advance_booking_availability`

```python
def get_advance_booking_availability(self, pickup_date, return_date):
    """
    Returns a list of CarInstances that are currently IN_USE (or BOOKED) 
    but will be free by `pickup_date`.
    """
    # Logic:
    # 1. Get turnaround buffer (e.g., 24 hours) from settings.
    # 2. Find instances of this car.
    # 3. For each, check if they are blocked by any booking overlapping the (REQUESTED dates + buffer).
    # 4. If NOT blocked for requested dates, but currently IN_USE, checks if (active_rental.return_date + buffer < pickup_date).
```

---

#### [NEW] [AdvanceBookingRequest](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/models.py)

**Purpose**: Audit trail for the negotiation process.

```python
class AdvanceBookingRequest(models.Model):
    booking = models.OneToOneField(Booking, on_delete=models.CASCADE)
    active_renter_booking = models.ForeignKey(Booking, related_name='received_requests', on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(choices=[('pending', 'Pending'), ('confirmed', 'Confirmed'), ('canceled', 'Canceled')])
    # ... timestamps for notifications ...
```

---

### 2. Business Logic & Concurrency (`bookings/helpers.py`)

#### [NEW] `assign_advance_instance(booking)`

**Crucial for preventing double-booking of "future slots".**

```python
@transaction.atomic
def assign_advance_instance(booking):
    """
    Finds a suitable instance that is currently busy but will be free later.
    Sets booking.blocks_car_instance without changing instance.status.
    Uses select_for_update() to ensure no one else grabs this future slot.
    """
    # 1. Get all instances for car
    # 2. Filter out instances blocked during booking.pickup_date -> booking.return_date
    #    (Check checks PENDING, APPROVED, PAID, PENDING_CONFIRMATION)
    # 3. Pick one (e.g. lowest mileage)
    # 4. booking.blocks_car_instance = instance
    # 5. booking.save()
```

#### [MODIFY] `check_advance_booking_eligibility`

- Validates if the user *can* make this booking (e.g. `Profile.can_book` logic override).

---

### 3. Integrations - Views Layer

#### [MODIFY] [Profile.can_book](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/users/models.py)

**Issue**: Currently blocks if *any* active booking exists.
**Fix**: Add `target_pickup_date` argument.

```python
def can_book(self, target_pickup_date=None):
    # ...
    # If target_pickup_date is provided, check if it's AFTER the return_date of the active booking.
    # If yes, ALLOW it (return True).
```

#### [MODIFY] [booking_step_1](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/views.py)

**Refinement**:

1. **Validation Phase**:
   - Currently: `if available_count <= 0: Fail`.
   - **New**:

     ```python
     if available_count <= 0:
         # Check for advance availability
         advance_eligible_instances = car.get_advance_booking_availability(pickup_dt, return_dt)
         if advance_eligible_instances:
             # Proceed BUT mark as 'is_advance_mode' in session/context
             # Show modal explaining "This is an Advance Booking"
         else:
             # Real failure
             fail()
     ```

2. **Context**:
   - Pass `is_advance_booking_possible = True/False` to template.
   - If true, the frontend can show the specific "Advance Booking" UI badges.

#### [MODIFY] [submit_booking](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/views.py)

**Refinement (Transaction Block)**:

1. Detect if it's an advance booking (based on availability checks or session flag).
2. If Advance:
   - Create Booking with `status=PENDING_CONFIRMATION`.
   - Call `assign_advance_instance(booking)` (This sets `blocks_car_instance`).
   - Trigger `notify_active_renter_task`.
3. If Standard:
   - Existing logic.

> [!IMPORTANT]
> **New Booking Status Added**: `PENDING_CONFIRMATION`
>
> This intermediate status indicates an advance booking that is waiting for the grace period (24-48 hours) to expire or for the active renter to confirm their return date.

> [!WARNING]
> **Strict "Future Slot" Locking**
>
> - Advance bookings will **lock a specific `CarInstance` via a new foreign key (`blocks_car_instance`)** but will **NOT** change the instance's status to `BOOKED` immediately (as it is currently `IN_USE`).
> - The `CarInstance` status will only update to `BOOKED` once the current active rental ends and the advance booking is confirmed/approved.

> [!CAUTION]
> **Extension Logic Change**
>
> - **Current Behavior**: Extensions are allowed if no future bookings exist.
> - **New Behavior**: Extensions will be **strictly blocked** if an advance booking exists on the *same specific car instance* for the requested dates.
> - **Mitigation**: The system will auto-suggest alternative vehicles if an extension is blocked.

---

## Proposed Changes

### 1. Core Models Layer

#### [MODIFY] [Booking](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/models.py)

**Changes to Status Choices** (Lines 9-17):

- Add: `PENDING_CONFIRMATION = "pending_confirmation", "Pending Confirmation"`

**New Fields**:

```python
# Advance Booking Specifics
is_advance_booking = models.BooleanField(default=False, help_text="True if this booking was made while the vehicle was in use")
blocks_car_instance = models.ForeignKey(
    CarInstance, 
    null=True, 
    blank=True, 
    related_name='blocked_by_bookings', 
    on_delete=models.SET_NULL,
    help_text="Specific instance reserved for this advance booking (does not change instance status)"
)
grace_period_expires = models.DateTimeField(null=True, blank=True, help_text="Auto-transition deadline")
notification_sent_to_active_renter = models.BooleanField(default=False)
conflicting_with_active_booking = models.ForeignKey(
    'self', 
    null=True, 
    blank=True, 
    on_delete=models.SET_NULL, 
    related_name='advance_requests',
    help_text="The active rental that this advance booking is waiting on"
)
```

**Modified Methods**:

- `can_extend()`: Update to check `blocks_car_instance` of other bookings.

```python
def can_extend(self):
    # ... existing statuses active check ...
    
    # NEW: Check for specific advance bookings blocking THIS instance
    blocking_advance_booking = Booking.objects.filter(
        blocks_car_instance=self.car_instance,
        pickup_date__lte=self.return_date + timedelta(days=30), # Check next 30 days
        status__in=[Booking.Status.PENDING_CONFIRMATION, Booking.Status.PENDING, Booking.Status.APPROVED]
    ).exists()
    
    if blocking_advance_booking:
        return False
        
    # ... strict future booking check ...
```

---

#### [MODIFY] [Car](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/rentals/models.py)

**Modified Method**: `get_available_count_for_dates`

- **Current**: Checks overlapping bookings.
- **Refinement**: Must now also count `PENDING_CONFIRMATION` bookings as "blocking" a slot.
- **Refinement**: Must also count bookings that have `blocks_car_instance` set, even if their status isn't standard "blocking".

**New Method**: `get_advance_booking_availability`

```python
def get_advance_booking_availability(self, pickup_date, return_date):
    """
    Returns a list of CarInstances that are currently IN_USE (or BOOKED) 
    but will be free by `pickup_date`.
    """
    # Logic:
    # 1. Get turnaround buffer (e.g., 24 hours) from settings.
    # 2. Find instances of this car.
    # 3. For each, check if they are blocked by any booking overlapping the (REQUESTED dates + buffer).
    # 4. If NOT blocked for requested dates, but currently IN_USE, checks if (active_rental.return_date + buffer < pickup_date).
```

---

#### [NEW] [AdvanceBookingRequest](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/models.py)

**Purpose**: Audit trail for the negotiation process.

```python
class AdvanceBookingRequest(models.Model):
    booking = models.OneToOneField(Booking, on_delete=models.CASCADE)
    active_renter_booking = models.ForeignKey(Booking, related_name='received_requests', on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(choices=[('pending', 'Pending'), ('confirmed', 'Confirmed'), ('canceled', 'Canceled')])
    # ... timestamps for notifications ...
```

---

### 2. Business Logic & Concurrency (`bookings/helpers.py`)

#### [NEW] `assign_advance_instance(booking)`

**Crucial for preventing double-booking of "future slots".**

```python
@transaction.atomic
def assign_advance_instance(booking):
    """
    Finds a suitable instance that is currently busy but will be free later.
    Sets booking.blocks_car_instance without changing instance.status.
    Uses select_for_update() to ensure no one else grabs this future slot.
    """
    # 1. Get all instances for car
    # 2. Filter out instances blocked during booking.pickup_date -> booking.return_date
    #    (Check checks PENDING, APPROVED, PAID, PENDING_CONFIRMATION)
    # 3. Pick one (e.g. lowest mileage)
    # 4. booking.blocks_car_instance = instance
    # 5. booking.save()
```

#### [MODIFY] `check_advance_booking_eligibility`

- Validates if the user *can* make this booking (e.g. `Profile.can_book` logic override).

---

### 3. Integrations - Views Layer

#### [MODIFY] [Profile.can_book](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/users/models.py)

**Issue**: Currently blocks if *any* active booking exists.
**Fix**: Add `target_pickup_date` argument.

```python
def can_book(self, target_pickup_date=None):
    # ...
    # If target_pickup_date is provided, check if it's AFTER the return_date of the active booking.
    # If yes, ALLOW it (return True).
```

#### [MODIFY] [booking_step_1](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/views.py)

**Refinement**:

1. **Validation Phase**:
   - Currently: `if available_count <= 0: Fail`.
   - **New**:

     ```python
     if available_count <= 0:
         # Check for advance availability
         advance_eligible_instances = car.get_advance_booking_availability(pickup_dt, return_dt)
         if advance_eligible_instances:
             # Proceed BUT mark as 'is_advance_mode' in session/context
             # Show modal explaining "This is an Advance Booking"
         else:
             # Real failure
             fail()
     ```

2. **Context**:
   - Pass `is_advance_booking_possible = True/False` to template.
   - If true, the frontend can show the specific "Advance Booking" UI badges.

#### [MODIFY] [submit_booking](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/views.py)

**Refinement (Transaction Block)**:

1. Detect if it's an advance booking (based on availability checks or session flag).
2. If Advance:
   - Create Booking with `status=PENDING_CONFIRMATION`.
   - Call `assign_advance_instance(booking)` (This sets `blocks_car_instance`).
   - Trigger `notify_active_renter_task`.
3. If Standard:
   - Existing logic.

---

## Verification Plan

### Automated Tests

1. **Concurrency Test**: Simulate 2 users trying to advance-book the *same* in-use car for the *same* future dates. Only 1 should succeed.
2. **Extensions Block Test**: Simulate Active Renter trying to extend *into* the Advance Booking dates. `can_extend()` must return False.
3. **Grace Period Expiry**: Verify the cron job correctly flips `PENDING_CONFIRMATION` -> `PENDING`.

### 5. Frontend & Templates Implementation

#### A. User Side (`bookings/templates/bookings/`)

1. **`partials/booking_step_1.html` (Selection Step)**
   - **Change**: Add conditional logic to the "Submit" button area.
   - **Logic**:

     ```django
     {% if is_advance_booking_possible %}
       <div class="alert alert-warning shadow-lg mb-4">
         <i class="fas fa-clock"></i>
         <span>This car is currently rented. Earliest pickup: {{ earliest_available_date }}</span>
       </div>
       <button ... class="btn-warning">Request Advance Booking</button>
     {% else %}
       <!-- Standard Button -->
     {% endif %}
     ```

   - **HTMX**: Ensure the `hx-post` passes `is_advance=true` if applicable.

2. **`partials/_booking_card.html` (Card Component)**
   - **Change**: Add unique styling for `PENDING_CONFIRMATION` status.
   - **Badge**:

     ```html
     {% elif booking.status == 'pending_confirmation' %}
     <span class="badge badge-warning gap-1">
         <i class="fas fa-hourglass-half animate-pulse"></i>
         Waiting for Return
     </span>
     ```

   - **Tooltip**: "Waiting for active renter to confirm return."

3. **`booking-list.html` (Main List)**
   - **Change**: Add a new tab or section filter for "Pending Confirmation".
   - **Logic**:

     ```html
     <a class="tab" ... hx-get="{% url 'booking_list' %}?status=pending_confirmation">
        Pending Confirmation
     </a>
     ```

#### B. Admin Side (`admin_panel/templates/admin_panel/`)

1. **`partials/_booking_card_list.html`**
   - **Change**: Display the `blocks_car_instance` info clearly.
   - **Logic**: Show "Shadow Block: [Plate Number]" effectively.

2. **`partials/_booking_detail_modal.html`**
   - **Change**: Add "Grace Period Control" buttons.
   - **Actions**:
     - [Force Confirm] (Bypass grace period)
     - [Cancel Request]

3. **`dashboard.html`**
   - **New Widget**: `partials/_widget_urgent_maintenance.html`
   - **Logic**: Loop through `maintenance_conflicts` passed from view.

---

### Manual Verification

1. **User A (Active)**: Rent Car X (Today -> Tomorrow).
2. **User B (Advance)**: Book Car X (Day after Tomorrow -> +3 days). Verify "Pending Confirmation".
3. **User A**: Try to extend. Verify "Extension Blocked" or "Alternative Offered" msg.
4. **Admin**: Check Admin Panel > Advance Bookings tab.
