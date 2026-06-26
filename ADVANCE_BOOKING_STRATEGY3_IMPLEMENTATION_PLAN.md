# Implementation Plan: Strategy 3 - Hybrid Advance Booking with Grace Period Negotiation

## Goal Description

Integrate a hybrid advance booking system that allows customers to book vehicles that are currently in use, with a grace period mechanism that notifies active renters of advance booking requests. This strategy balances automation with flexibility, reducing conflicts while maintaining a good customer experience.

**Current System Limitation**: Users cannot book a car if it's currently in use (`status='in_use'`), even if the requested pickup date is after the active rental's return date. This creates revenue loss and poor UX.

**New Capability**: Enable advance bookings for in-use vehicles while protecting active renters with notification and extension priority.

---

## User Review Required

> [!IMPORTANT]
> **New Booking Status Added**: `PENDING_CONFIRMATION`
>
> This intermediate status indicates an advance booking that is waiting for the grace period (24-48 hours) to expire or for the active renter to confirm their return date. This differs from `PENDING` which is used for standard bookings awaiting admin approval.

> [!WARNING]
> **Breaking Change to Booking Flow**
>
> - Advance bookings will not immediately show as `PENDING` in the admin panel
> - They will appear as `PENDING_CONFIRMATION` and auto-transition to `PENDING` after the grace period
> - Admin staff need to understand this new status to avoid confusion

> [!CAUTION]
> **Extension Request Behavior Change**
>
> The existing `can_extend()` method currently checks if the user has future bookings. With advance bookings, this logic needs refinement:
>
> - If an advance booking exists on the same vehicle instance, extension should be blocked OR
> - Customer should be offered alternative vehicles OR  
> - Admin should be notified to manually resolve the conflict
>
> **Decision Required**: Which approach do you prefer?
>
> 1. **Block extension entirely** (safest, least friction)
> 2. **Auto-suggest alternatives** (more complex, better UX)
> 3. **Manual admin resolution** (flexible, requires staff involvement)

---

## Proposed Changes

### Core Models Layer

#### [MODIFY] [Booking](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/models.py)

**Changes to Status Choices** (Lines 9-17):

- Add new status: `PENDING_CONFIRMATION = "pending_confirmation", "Pending Confirmation"`
- This status represents an advance booking in the grace period waiting for confirmation

**New Fields to Add**:

```python
# Advance Booking Fields
is_advance_booking = BooleanField(default=False, help_text="True if this booking was made while the vehicle was in use")
blocks_car_instance = ForeignKey(CarInstance, null=True, blank=True, related_name='blocked_by_booking', help_text="Specific instance this advance booking will use")
grace_period_expires = DateTimeField(null=True, blank=True, help_text="When the PENDING_CONFIRMATION status auto-transitions to PENDING")
notification_sent_to_active_renter = BooleanField(default=False, help_text="Track if active renter was notified")
conflicting_with_booking = ForeignKey('self', null=True, blank=True, on_delete=SET_NULL, related_name='advance_bookings_conflicting', help_text="Reference to the active booking this advance booking conflicts with")
```

**Modified Methods**:

- `can_extend()` (Lines 228-251): Add logic to check for advance bookings on the same `car_instance`
- `save()` (Lines 90-180): Add validation for advance bookings to prevent double-booking the same instance

**New Methods to Add**:

```python
def is_grace_period_active(self):
    """Check if this advance booking is still in grace period"""
    
def can_be_confirmed(self):
    """Check if grace period expired and booking can transition to PENDING"""
    
def get_conflicting_active_rental(self):
    """Return the active rental this advance booking conflicts with (if any)"""
```

---

#### [MODIFY] [Car](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/rentals/models.py#L164-203)

**Modified Methods**:

- `get_available_count_for_dates()` (Lines 164-203):
  - Current logic only checks `PENDING`, `APPROVED`, `PAID` bookings
  - **Add**: Check for `PENDING_CONFIRMATION` bookings
  - **Add**: Account for `blocks_car_instance` field to ensure instance-level reservation

**New Method to Add**:

```python
def get_advance_booking_eligibility(self, pickup_date, return_date):
    """
    Check if this car can accept an advance booking for the given dates.
    
    Must validate:
    1. Grace period availability
    2. **Maintenance Buffer**: pickup_date must be >= active_rental.return_date + BUFFER_DAYS
    
    Returns:
        dict: {
            'eligible': bool,
            'reason': str,
            'active_rentals': QuerySet,
            'available_after': date or None
        }
    """

def get_blocked_instance_status(self):
    """Return the current status of the reserved instance"""

```

---

#### [NEW] [AdvanceBookingRequest](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/models.py)

**Purpose**: Track the workflow of advance booking requests separately from the main Booking model for audit trail and analytics.

```python
class AdvanceBookingRequest(models.Model):
    """
    Audit trail for advance booking requests.
    Tracks grace period, notifications, and resolution.
    """
    
    class Resolution(models.TextChoices):
        PENDING = 'pending', 'Pending'
        CONFIRMED = 'confirmed', 'Confirmed'  # Grace period expired, booking confirmed
        RESCHEDULED = 'rescheduled', 'Rescheduled'  # Customer B accepted different dates
        ALTERNATIVE_OFFERED = 'alternative', 'Alternative Offered'  # Customer B offered different car
        CANCELED_BY_CUSTOMER = 'canceled_customer', 'Canceled by Customer'
        CANCELED_BY_CONFLICT = 'canceled_conflict', 'Canceled Due to Conflict'  # Active renter extended
    
    booking = ForeignKey(Booking, on_delete=CASCADE, related_name='advance_requests')
    conflicting_booking = ForeignKey(Booking, on_delete=SET_NULL, null=True, related_name='blocked_advance_requests')
    created_at = DateTimeField(auto_now_add=True)
    grace_period_started = DateTimeField(auto_now_add=True)
    grace_period_ends = DateTimeField()
    resolution = CharField(max_length=20, choices=Resolution.choices, default=Resolution.PENDING)
    resolution_notes = TextField(blank=True)
    admin_notified = BooleanField(default=False)
    customer_notified = BooleanField(default=False)
    active_renter_notified = BooleanField(default=False)
```

---

### Notification System

#### [MODIFY] [Notification](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/admin_panel/models.py#L6-92)

**Changes to NotificationType** (Lines 7-16):

- Add: `ADVANCE_BOOKING_REQUESTED = 'advance_booking_requested', 'Advance Booking Requested'`
- Add: `ADVANCE_BOOKING_CONFIRMED = 'advance_booking_confirmed', 'Advance Booking Confirmed'`
- Add: `EXTENSION_BLOCKED_BY_ADVANCE = 'extension_blocked', 'Extension Blocked by Advance Booking'`
- Add: `ADVANCE_BOOKING_CONFLICT = 'advance_conflict', 'Advance Booking Conflict'`

**New Notification Triggers**:

1. When Customer B creates advance booking → Notify Customer A (active renter) + Admin
2. When grace period expires → Notify Customer B + Admin
3. When Customer A tries to extend → Notify if blocked by advance booking
4. When conflict resolution needed → Notify Admin
5. **Urgent**: When advance booking pickup is in 24h but instance is still in MAINTENANCE
6. **Alert**: When instance enters MAINTENANCE but has upcoming advance booking within 3 days

---

### Business Logic Layer

#### [MODIFY] [bookings/helpers.py](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/helpers.py)

**New Helper Functions**:

```python
def check_advance_booking_eligibility(car, pickup_date, return_date, user):
    """
    Check if user can create an advance booking.
    
    Returns:
        tuple: (eligible: bool, message: str, conflicting_booking: Booking or None)
    """

def create_advance_booking(car, booking_details, user):
    """
    Create a booking with PENDING_CONFIRMATION status.
    Automatically assigns a grace period and sends notifications.
    
    Returns:
        tuple: (booking: Booking, advance_request: AdvanceBookingRequest)
    """

def notify_active_renter_of_advance_booking(active_booking, advance_booking):
    """
    Send notification to Customer A that Customer B wants their vehicle.
    """

def finalize_advance_booking(advance_request):
    """
    Called when grace period expires.
    Transitions booking from PENDING_CONFIRMATION to PENDING.
    """

def handle_extension_conflict(active_booking, new_return_date):
    """
    Check if extension conflicts with advance booking.
    
    Returns:
        tuple: (allowed: bool, reason: str, conflicting_advance_booking: Booking or None)
    """
```

**Modified Helper Functions**:

- `find_available_instance()` (Lines 17-43): Add parameter to filter out instances blocked by advance bookings
- `check_and_cancel_expired_bookings()` (Lines 321-368): Add logic to auto-confirm expired `PENDING_CONFIRMATION` bookings

---

### View Layer - User-Facing

#### [MODIFY] [rentals/views.py](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/rentals/views.py)

**Modified Functions**:

**`filter_cars()` (Lines 61-110)**:

- **Current**: Only shows cars with `instances__status='available'`
- **New**: Also show cars that have instances in `'in_use'` with availability after their return date
- **Add annotation**: `earliest_available_date` for in-use cars

**`book_car()` (Lines 173-249)**:

- **Current**: Redirects with error if user has active booking
- **New**: Allow advance bookings if pickup date is after active rental's return date

---

#### [MODIFY] [bookings/views.py](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/views.py)

**Modified Functions**:

**`booking_step_1()` (Lines 170-416)**:

- **Current**: Checks `car.get_available_count_for_dates()` and blocks if 0
- **New**: If count is 0, check if car has instances in use with return dates before pickup
  - If yes, call `check_advance_booking_eligibility()`
  - Show advance booking modal with grace period explanation
- **Add**: Grace period duration configuration from settings

**`submit_booking()` (Lines 510-745)**:

- **Current**: Creates booking with status `PENDING`
- **New**: If `is_advance_booking=True`, create with status `PENDING_CONFIRMATION`
  - Call `create_advance_booking()` helper
  - Set `grace_period_expires` to now + GRACE_PERIOD_HOURS
  - Send notifications to active renter and admin
  - Skip instance assignment (will be assigned after confirmation)

**New Functions to Add**:

```python
@login_required
def advance_booking_modal(request, car_id):
    """
    Display modal explaining advance booking process.
    Shows active rentals and their return dates.
    """

@login_required  
def confirm_advance_booking(request, booking_id):
    """
    Customer B confirms they understand grace period.
    Transitions advance booking workflow.
    """

@login_required
def active_renter_response(request, booking_id):
    """
    Customer A confirms return date or requests extension.
    Handles response to advance booking notification.
    """
```

**`check_extension_feasibility()` (Lines 1380-1443)**:

- **Current**: Checks instance-level availability
- **New**: Check for advance bookings on the same `car_instance`
  - If advance booking exists, return `(False, "Extension blocked by pending advance booking")`
  - Notify admin for manual resolution

**`extension_modal()` (Lines 1320-1344)**:

- **New**: Display warning if advance booking exists on the same vehicle

---

### View Layer - Admin Panel

#### [MODIFY] [admin_panel/views.py](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/admin_panel/views.py)

**Modified Functions**:

**`booking_list_partial()` (Lines 894-1301)**:

- **Add tab**: "Advance Bookings" showing bookings with `status=PENDING_CONFIRMATION`
- **Add filter**: Show `grace_period_expires` countdown
- **Add action button**: "Confirm Now" (bypass grace period manually)
- **Add action button**: "Resolve Conflict" (opens conflict resolution modal)

**New Functions to Add**:

```python
@staff_required
def advance_bookings_tab(request):
    """
    Dedicated tab for viewing and managing advance bookings.
    Shows grace period status, notifications sent, conflicts.
    """

@staff_required
def resolve_advance_booking_conflict(request, booking_id):
    """
    Modal for admin to manually resolve conflicts.
    Options:
    - Contact Customer A to confirm return
    - Contact Customer B to offer alternative
    - Bypass grace period
    - Cancel advance booking
    """

@staff_required  
def confirm_advance_booking_early(request, booking_id):
    """
    Admin bypasses grace period and confirms advance booking immediately.
    """

@staff_required
def check_instance_readiness(request):
    """
    Dashboard view to show advance bookings approaching pickup 
    where instance is still in MAINTENANCE.
    """
```

**`adminBookings.html` Template Updates**:

- Add "Advance Bookings" tab
- Show badge count for `PENDING_CONFIRMATION` bookings

---

### Management Commands

#### [NEW] [bookings/management/commands/process_advance_bookings.py](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/management/commands/process_advance_bookings.py)

**Purpose**: Cron job to automatically process expired grace periods.

```python
class Command(BaseCommand):
    help = 'Process advance bookings with expired grace periods'

    def handle(self, *args, **options):
        """
        1. Find PENDING_CONFIRMATION bookings with grace_period_expires < now
        2. Call finalize_advance_booking() for each
        3. Send confirmation notifications
        4. Log results
        """
```

**Suggested Cron Schedule**: Every 15 minutes

---

### Template Layer

#### [NEW] [bookings/templates/bookings/partials/_advance_booking_modal.html](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/templates/bookings/partials/_advance_booking_modal.html)

**Content**:

- Explanation of advance booking system
- List of active rentals on this car with return dates
- Grace period duration (24-48 hours)
- What happens after grace period
- Confirmation button

#### [NEW] [bookings/templates/bookings/partials/_advance_booking_card.html](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/templates/bookings/partials/_advance_booking_card.html)

**Content**:

- Visual distinction from regular booking cards
- Grace period countdown timer
- Status: "Waiting for Confirmation"
- Expected confirmation date
- Cancel button

#### [MODIFY] [bookings/templates/bookings/partials/_booking_card.html](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/templates/bookings/partials/_booking_card.html)

**Changes**:

- Add visual indicator if booking has advance bookings conflicting
- Show "Extension Restricted" badge if `can_extend()` returns false due to advance booking
- Show "Maintenance Prep Needed" badge if booking is upcoming and instance is in MAINTENANCE

#### [NEW] [admin_panel/templates/admin_panel/partials/_advance_booking_row.html](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/admin_panel/templates/admin_panel/partials/_advance_booking_row.html)

**Content**:

- Shows advance booking details
- Grace period countdown
- Notifications sent status
- Conflict resolution actions

#### [NEW] [admin_panel/templates/admin_panel/partials/_conflict_resolution_modal.html](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/admin_panel/templates/admin_panel/partials/_conflict_resolution_modal.html)

**Content**:

- Shows both Customer A and Customer B details
- Dates involved
- Resolution options (contact, reschedule, cancel)
- Notes field for admin

---

### Configuration

#### [MODIFY] [config/settings.py](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/config/settings.py)

**New Settings to Add**:

```python
# Advance Booking Configuration
ADVANCE_BOOKING_ENABLED = True
ADVANCE_BOOKING_GRACE_PERIOD_HOURS = 48  # 24-48 hours recommended
ADVANCE_BOOKING_MAX_DAYS_AHEAD = 90  # How far in advance can users book
ADVANCE_BOOKING_NOTIFICATION_METHODS = ['email', 'sms', 'in-app']
ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS = 2  # Mandatory gap between return and next pickup
```

---

### URL Configuration

#### [MODIFY] [bookings/urls.py](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/urls.py)

**New URL Patterns**:

```python
path('advance-booking-modal/<int:car_id>/', views.advance_booking_modal, name='advance_booking_modal'),
path('confirm-advance-booking/<int:booking_id>/', views.confirm_advance_booking, name='confirm_advance_booking'),
path('active-renter-response/<int:booking_id>/', views.active_renter_response, name='active_renter_response'),
```

#### [MODIFY] [admin_panel/urls.py](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/admin_panel/urls.py)

**New URL Patterns**:

```python
path('advance-bookings/', views.advance_bookings_tab, name='advance_bookings_tab'),
path('resolve-conflict/<int:booking_id>/', views.resolve_advance_booking_conflict, name='resolve_conflict'),
path('confirm-advance-early/<int:booking_id>/', views.confirm_advance_booking_early, name='confirm_advance_early'),
```

---

## System Flow Changes

### Current Booking Flow

```
Customer searches car → Check availability → Book → Admin approves → Payment → Pickup
```

### New Advance Booking Flow

```
Customer searches car (in use) 
    ↓
Check: Is pickup_date > active_rental.return_date?
    ↓ YES
Show "Advance Booking Available" option
    ↓
    ↓
Check: Is pickup_date > (active_rental.return_date + 2 days)?
    ↓ YES
Show "Advance Booking Available" option
    ↓
Customer creates advance booking
    ↓
Status: PENDING_CONFIRMATION (grace period starts)
    ↓
Notify active renter (Customer A)
    ↓
Grace Period (24-48 hours)
    ├── Customer A confirms return → Advance booking transitions to PENDING
    ├── Customer A requests extension → Conflict resolution (admin or auto-suggest alternatives)
    └── Grace period expires → Auto-transition to PENDING
    ↓
Admin approves → Payment → Instance assigned → Pickup
```

### Extension Flow with Advance Booking

**Current**:

```
Customer clicks "Extend" → Validate dates → Create BookingExtension → Payment
```

**Modified**:

```
Customer clicks "Extend" 
    ↓
Check: Does this car_instance have advance bookings?
    ↓ YES
    ├── Block extension OR
    ├── Suggest alternative vehicles OR
    └── Queue for admin resolution
    ↓ NO
Validate dates → Create BookingExtension → Payment
```

---

## Potential Conflicts & Mitigation

### Conflict 1: Double-Booking Risk

**Scenario**: Customer A extends, Customer B's advance booking already exists.

**Current Code Location**: `Booking.can_extend()` (Lines 228-251)

**Mitigation**:

- Modify `can_extend()` to check for `PENDING_CONFIRMATION` bookings on the same `car_instance`
- Return `False` if advance booking exists with `pickup_date <= new_return_date`
- Surface this in the extension modal UI

---

### Conflict 2: Instance Assignment Race Condition

**Scenario**: Admin approves two advance bookings for the same car instance simultaneously.

**Current Code Location**: `assign_car_instance_to_booking()` in [helpers.py](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/helpers.py#L47-110)

**Mitigation**:

- Add `blocks_car_instance` field to Booking model
- Assign specific instance during advance booking creation (not during approval)
- Use `select_for_update()` when assigning `blocks_car_instance`

---

### Conflict 3: Grace Period Auto-Transition Timing

**Scenario**: Cron job runs exactly when admin manually confirms advance booking.

**Current Code Location**: None (new management command)

**Mitigation**:

- Use `select_for_update()` in cron job when fetching bookings to process
- Check status again before transition: `if booking.status == 'PENDING_CONFIRMATION'`
- Add `updated_at` check to prevent race conditions

---

### Conflict 4: Notification Spam

**Scenario**: Multiple advance bookings on the same car, active renter gets spammed.

**Current Code Location**: None (new notification system)

**Mitigation**:

- Add `notification_sent_to_active_renter` flag to Booking
- Only send notification once per active rental, aggregate multiple advance requests
- Send daily digest instead of real-time for multiple requests

---

### Conflict 5: User Confusion with Statuses

**Scenario**: Customer doesn't understand why booking shows "Pending Confirmation" vs "Pending".

**Current Code**: `booking_list()` in [bookings/views.py](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/views.py#L73-131)

**Mitigation**:

- Add clear UI explanation in booking card
- Show countdown timer for grace period
- Add tooltip/help icon explaining the difference
- Email confirmation with grace period explanation

---

### Conflict 6: Profile.can_book() Restriction

**Scenario**: Verified user with active rental tries to create advance booking but is blocked.

**Current Code**: `Profile.can_book()` in [users/models.py](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/users/models.py#L51-111)

**Mitigation**:

- Modify `can_book()` logic (Lines 88-99): Allow advance bookings if `pickup_date > active_rental.return_date`
- Add parameter: `can_book(allow_advance=True)`
- Update validation in `booking_step_1()` to pass this parameter

---

### Conflict 7: Instance Not Ready (Maintenance Delay)

**Scenario**: Customer B's pickup is tomorrow, but car is still in MAINTENANCE from Customer A's return.

**Current Code Location**: None (new validation logic)

**Mitigation**:

- **System**: Daily cron job checks upcoming advance bookings (72h, 48h, 24h warnings)
- **Admin**: "Urgent Maintenance" dashboard showing blocked instances
- **Fallback**: Admin can assign different compatible instance if original is stuck in shop

---

## Database Migrations

### Migration 1: Add Booking Fields

```python
# bookings/migrations/000X_add_advance_booking_fields.py

operations = [
    migrations.AddField('Booking', 'is_advance_booking', BooleanField(default=False)),
    migrations.AddField('Booking', 'blocks_car_instance', ForeignKey(...)),
    migrations.AddField('Booking', 'grace_period_expires', DateTimeField(null=True)),
    migrations.AddField('Booking', 'notification_sent_to_active_renter', BooleanField(default=False)),
    migrations.AddField('Booking', 'conflicting_with_booking', ForeignKey(...)),
    migrations.AlterField('Booking', 'status', CharField(max_length=20, choices=...)),  # Add PENDING_CONFIRMATION
]
```

### Migration 2: Create AdvanceBookingRequest Model

```python
# bookings/migrations/000X_create_advance_booking_request.py

operations = [
    migrations.CreateModel('AdvanceBookingRequest', fields=[...]),
]
```

### Migration 3: Add Notification Types

```python
# admin_panel/migrations/000X_add_advance_booking_notifications.py

operations = [
    migrations.AlterField('Notification', 'notification_type', CharField(choices=...)),
]
```

---

## Testing Checklist

### Unit Tests

- [ ] `Booking.is_grace_period_active()` returns correct boolean
- [ ] `Booking.can_extend()` blocks extension when advance booking exists
- [ ] `Car.get_advance_booking_eligibility()` correctly identifies conflicts
- [ ] `check_advance_booking_eligibility()` validates all edge cases

### Integration Tests

- [ ] Advance booking creation flow (Customer → Notification → Grace period)
- [ ] Grace period expiration auto-transition
- [ ] Extension blocked by advance booking
- [ ] Admin manual conflict resolution
- [ ] Instance assignment after grace period

### End-to-End Tests

- [ ] **Scenario 1**: Customer B books while Customer A is driving, grace period expires, booking confirmed
- [ ] **Scenario 2**: Customer B books, Customer A extends, conflict detected
- [ ] **Scenario 3**: Admin manually confirms advance booking early
- [ ] **Scenario 4**: Multiple advance bookings on same car, proper queue handling
- [ ] **Scenario 5**: Advance booking canceled during grace period

---

## Deployment Strategy

### Phase 1: Model & Database (Week 1)

1. Create migrations for new fields
2. Add `AdvanceBookingRequest` model
3. Update `Notification` choices
4. Run migrations on staging
5. Verify data integrity

### Phase 2: Business Logic (Week 2)

1. Implement helper functions
2. Modify `can_extend()` method
3. Update availability checking logic
4. Add notification triggers
5. Unit test all new functions

### Phase 3: User Interface (Week 3)

1. Create advance booking modal
2. Update booking cards UI
3. Add grace period countdown
4. Modify car listing to show in-use cars with future availability
5. Integration testing

### Phase 4: Admin Panel (Week 4)

1. Add "Advance Bookings" tab
2. Create conflict resolution modal
3. Add admin action buttons
4. Test admin workflows

### Phase 5: Automation & Monitoring (Week 5)

1. Implement management command
2. Set up cron job
3. Add logging and monitoring
4. Load testing for race conditions
5. Deploy to production

### Phase 6: Post-Launch (Ongoing)

1. Monitor grace period expiration success rate
2. Track conflict resolution methods
3. Gather user feedback
4. Optimize notification timing

---

## Verification Plan

### Automated Tests

Run comprehensive test suite:

```bash
# Test advance booking creation
python manage.py test bookings.tests.AdvanceBookingTestCase

# Test grace period processing
python manage.py test bookings.tests.GracePeriodTestCase

# Test conflict resolution
python manage.py test bookings.tests.ConflictResolutionTestCase

# Test extension blocking
python manage.py test bookings.tests.ExtensionAdvanceBookingTestCase
```

### Manual Verification

1. **Customer Perspective**:
   - Search for in-use car
   - Create advance booking
   - Verify grace period countdown displays
   - Check notification received
   - Verify status transitions correctly

2. **Active Renter Perspective**:
   - Receive advance booking notification
   - Attempt to extend rental
   - Verify extension blocked/alternative offered
   - Confirm return date

3. **Admin Perspective**:
   - View advance bookings tab
   - Check grace period status
   - Test manual confirmation
   - Resolve conflicts
   - Verify notifications sent

### Performance Testing

- [ ] Load test: 100 concurrent advance booking requests
- [ ] Race condition test: Simultaneous extension + advance booking
- [ ] Cron job performance: Process 500 expired grace periods
- [ ] Database query optimization: Use `select_related()` and `prefetch_related()`

### Data Integrity Testing

- [ ] No double-booking of car instances
- [ ] Grace period always transitions correctly
- [ ] Notifications always sent
- [ ] Audit trail complete in `AdvanceBookingRequest`
