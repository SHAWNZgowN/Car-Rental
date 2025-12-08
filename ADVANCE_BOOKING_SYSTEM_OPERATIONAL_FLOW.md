# Detailed Operational Flow - Advance Booking System

## Table of Contents

1. [Normal Booking Flow (Existing)](#normal-booking-flow-existing)
2. [Advance Booking Creation Flow](#advance-booking-creation-flow)
3. [Grace Period Management](#grace-period-management)
4. [Extension Request Flow (With Advance Booking)](#extension-request-flow-with-advance-booking)
5. [Admin Operations Flow](#admin-operations-flow)
6. [Automated Background Processes](#automated-background-processes)
7. [Conflict Resolution Scenarios](#conflict-resolution-scenarios)

---

## Normal Booking Flow (Existing)

**Baseline flow for comparison**

### Step 1: Customer Searches for Cars

```
User visits home page → Applies filters (brand, category, etc.) → Views available cars
```

**System Actions**:

- Query: `Car.objects.filter(instances__status='available').distinct()`
- Display: Only cars with at least one available instance
- UI shows: Price, image, specifications

---

### Step 2: Customer Selects Car & Dates

```
Click "Book Now" → Select dates (pickup/return) → Select time → Choose location
```

**System Validations**:

1. Check: `pickup_date >= today`
2. Check: `return_date >= pickup_date`
3. Check: User has no active rental blocking this date (if `has_active_rental()`)
4. Check: Global pickup date not occupied (one-pickup-per-day rule)
5. Call: `car.get_available_count_for_dates(pickup_date, return_date)`
   - If count > 0 → Proceed
   - If count = 0 → Show error (currently)

**Database Queries**:

```sql
-- Availability check
SELECT COUNT(*) FROM rentals_carinstance 
WHERE car_id = X AND status != 'maintenance'
MINUS overlapping bookings count
```

---

### Step 3: Booking Submission

```
Fill personal info → Upload documents → Review summary → Submit
```

**System Actions**:

1. Validate documents (Valid ID required, Driver's License for self-drive)
2. Calculate costs (base price + driver fee + convenience fee)
3. **Transaction Start**:
   - Create `Booking` with status `PENDING`
   - Call `find_available_instance(car, for_update=True)`
   - Assign instance, set instance status to `BOOKED`
   - Create notifications for admins
4. **Transaction Commit**
5. Redirect to booking list

**Database Changes**:

- `INSERT INTO bookings_booking (...) VALUES (...)`
- `UPDATE rentals_carinstance SET status='booked' WHERE id=X`
- `INSERT INTO admin_panel_notification (...) FOR each admin`

---

### Step 4: Admin Approval

```
Admin views "Bookings" tab → Reviews booking → Clicks "Approve"
```

**System Actions**:

1. Update booking status: `PENDING` → `APPROVED`
2. Set `grace_period_expires` = now + BOOKING_EXPIRY_SECONDS
3. Notify customer: "Booking approved, please pay within X hours"
4. Start expiry countdown timer (frontend + backend)

---

### Step 5: Payment

```
Customer clicks "Pay Now" → PayMongo checkout → Payment succeeds
```

**System Actions**:

1. Create `Payment` record with payment_intent_id
2. Update booking status: `APPROVED` → `PAID`
3. Update instance status: `BOOKED` → remains `BOOKED` (until pickup)
4. Notify customer: "Payment successful, pickup details"
5. Notify admin: "Booking paid, prepare vehicle"

---

### Step 6: Pickup

```
Customer arrives → Admin marks "Picked Up" → Customer drives away
```

**System Actions**:

1. Admin action: Mark pickup complete
2. Update instance status: `BOOKED` → `IN_USE`
3. Record pickup timestamp
4. If driver requested: Update driver status to `UNAVAILABLE`

---

### Step 7: Return

```
Customer returns car → Admin inspects → Marks "Returned"
```

**System Actions**:

1. Admin checks for penalties (late, damage, fuel)
2. If penalties: Create `Penalty` records, status → `PENALTY`
3. If clean: Update status → `COMPLETED`
4. Update instance status: `IN_USE` → `AVAILABLE`
5. Update driver status (if applicable): `UNAVAILABLE` → `AVAILABLE`
6. If first completed booking: Update `Profile.status` → `VERIFIED`

---

## Advance Booking Creation Flow

**New flow when car is in use but available later**

### Step 1: Customer Searches During In-Use Period

```
User searches cars → Some cars show "In Use - Available from [DATE]"
```

**System Changes**:

- Modified query in `filter_cars()` view:

  ```
  Display cars that:
  - Have instances with status='available' OR
  - Have instances with status='in_use' AND earliest_return_date + 48h_BUFFER < user's_pickup_date
  ```

**UI Changes**:

- **Date Picker Logic**:
  - Disable dates: `active_return_date` + 1 day + 2 days
  - Minimum selectable date = `active_return_date` + 3 days (Maintenance Buffer)
- Available cars: Green badge "Available Now"
- In-use cars: Orange badge "Available from Dec 15"
- Clicking in-use car shows advance booking option

---

### Step 2: Customer Initiates Advance Booking

```
Click "Book in Advance" → System displays advance booking modal
```

**Modal Content**:

```
⚠️ ADVANCE BOOKING

This vehicle is currently rented until December 12, 2025.

HOW IT WORKS:
1. You submit a booking request for Dec 13-20
2. Grace period (48 hours) starts
3. Active renter is notified and can confirm their return
4. After grace period, your booking is confirmed
5. Admin approves, you pay, and vehicle is reserved

Current active rental returns: Dec 12, 2025
Your pickup: Dec 13, 2025 ✓ No conflict
Grace period: 48 hours

[Understand & Continue] [Cancel]
```

**System Actions**:

- Query active rentals on this car:

  ```sql
  SELECT * FROM bookings_booking 
  WHERE car_id = X 
    AND status = 'paid' 
    AND car_instance__status = 'in_use'
  ORDER BY return_date DESC
  ```

---

### Step 3: Advance Booking Submission

```
Customer fills dates → Submits booking
```

**System Actions (Modified `submit_booking()` view)**:

1. **Detect advance booking scenario**:

   ```python
   # Check if car has in-use instances
   active_rentals = get_active_rentals_for_car(car)
   
   if active_rentals.exists():
       latest_return = active_rentals.first().return_date
       
       # MANDATORY BUFFER CHECK
       min_pickup_date = latest_return + timedelta(days=2) # 48h buffer
       
       if pickup_date < min_pickup_date:
           raise ValidationError("Minimum 48h buffer required for maintenance")
           
       if pickup_date > latest_return:
           is_advance_booking = True
   ```

2. **Transaction Start**:
   - Create `Booking` with:
     - status = `PENDING_CONFIRMATION`
     - is_advance_booking = `True`
     - grace_period_expires = now + 48 hours
     - conflicting_with_booking = active_rental.id

   - Find and **reserve specific instance**:

     ```python
     # Find the instance currently in use
     instance = active_rental.car_instance
     
     # Reserve it for advance booking
     booking.blocks_car_instance = instance
     ```

   - Create `AdvanceBookingRequest`:
     - booking = new_booking
     - conflicting_booking = active_rental
     - grace_period_ends = now + 48 hours
     - resolution = `PENDING`

3. **Notifications**:
   - **To Customer A (Active Renter)**:

     ```
     🚗 Advance Booking Request
     
     Another customer wants to book your vehicle (Toyota Vios ABC-123) 
     starting December 13.
     
     Your current return date: December 12
     
     If you plan to extend, please submit an extension request within 
     48 hours. After that, this advance booking will be confirmed.
     
     [View Details] [Extend Rental]
     ```

   - **To Customer B (Advance Booker)**:

     ```
     ⏳ Advance Booking Submitted
     
     Your advance booking is in grace period (48 hours).
     
     What happens next:
     • Active renter is notified
     • If they don't extend, your booking auto-confirms
     • You'll receive confirmation email
     
     Expected confirmation: December 5, 1:00 PM
     
     Status: PENDING CONFIRMATION
     ```

   - **To Admin Staff**:

     ```
     📋 New Advance Booking
     
     Booking #145 (Advance) - Toyota Vios
     Customer: John Doe
     Dates: Dec 13-20
     Conflicts with: Booking #142 (Active - Jane Smith)
     Grace period ends: Dec 5, 1:00 PM
     
     [View Details] [Resolve Now]
     ```

4. **Transaction Commit**

**Database Changes**:

```sql
INSERT INTO bookings_booking (
    status = 'pending_confirmation',
    is_advance_booking = true,
    blocks_car_instance_id = 5,
    grace_period_expires = '2025-12-05 13:00:00',
    conflicting_with_booking_id = 142,
    ...
);

INSERT INTO bookings_advancebookingrequest (
    booking_id = 145,
    conflicting_booking_id = 142,
    grace_period_ends = '2025-12-05 13:00:00',
    resolution = 'pending'
);

INSERT INTO admin_panel_notification (...) -- 3 notifications
```

---

## Grace Period Management

**48-hour window for conflict resolution**

### Timeline Example

```
Day 1, 1:00 PM: Advance booking submitted → Grace period starts
Day 1-3: Active renter can extend, cancel, or do nothing
Day 3, 1:00 PM: Grace period expires → Auto-confirmation triggered
```

### During Grace Period - Active Renter Actions

#### Action A: Does Nothing

```
No action from Customer A
```

**System Actions**:

- Wait for grace period expiration
- Cron job will auto-confirm (see Automated Processes below)

---

#### Action B: Confirms Return Date

```
Customer A clicks "Confirm Return" in notification
```

**System Actions**:

1. Mark active rental as "return confirmed"
2. Update `AdvanceBookingRequest.resolution` = `CONFIRMED`
3. Immediately transition advance booking:
   - status: `PENDING_CONFIRMATION` → `PENDING`
4. Notify Customer B: "Good news! Your booking is confirmed early"
5. Notify admin: "Advance booking confirmed, proceed with approval"

**Database Updates**:

```sql
UPDATE bookings_booking 
SET status = 'pending' 
WHERE id = 145;

UPDATE bookings_advancebookingrequest 
SET resolution = 'confirmed', 
    resolution_notes = 'Active renter confirmed return date'
WHERE booking_id = 145;
```

---

#### Action C: Requests Extension

```
Customer A clicks "Extend Rental" → Selects new return date
```

**System Validation**:

1. Check if new_return_date conflicts with advance booking:

   ```python
   advance_bookings = Booking.objects.filter(
       blocks_car_instance = active_rental.car_instance,
       is_advance_booking = True,
       status = 'pending_confirmation'
   )
   
   for advance in advance_bookings:
       if new_return_date >= advance.pickup_date:
           # CONFLICT DETECTED
           return block_extension_with_alternatives()
   ```

2. **If conflict detected** (new return date >= advance booking pickup):
   - **Block extension**
   - Show modal:

     ```
     ❌ Extension Unavailable
     
     This vehicle has a confirmed advance booking starting Dec 13.
     Your requested extension (until Dec 15) conflicts.
     
     ✅ Alternative Options:
     • Book another vehicle for Dec 13-15
     • Return on time (Dec 12)
     • Contact support for special assistance
     
     [Browse Available Cars] [Contact Support]
     ```

3. **If no conflict** (new return date < advance booking pickup):
   - Allow extension normally
   - Update advance booking grace period if needed

---

### Grace Period Expiration - Auto-Confirmation

**Triggered by cron job every 15 minutes**

```
Cron runs → Finds expired grace periods → Auto-confirms bookings
```

**System Actions (in `process_advance_bookings.py` management command)**:

```python
# Pseudocode
expired_grace_periods = AdvanceBookingRequest.objects.filter(
    resolution = 'pending',
    grace_period_ends__lte = timezone.now()
)

for request in expired_grace_periods:
    with transaction.atomic():
        booking = request.booking
        
        # Double-check no conflict occurred during grace period
        conflicts = check_for_new_conflicts(booking)
        
        if not conflicts:
            # Auto-confirm
            booking.status = 'pending'  # Now admin can approve
            booking.save()
            
            request.resolution = 'confirmed'
            request.resolution_notes = 'Grace period expired, auto-confirmed'
            request.save()
            
            # Notifications
            notify_customer_b("Your advance booking is confirmed!")
            notify_admin("Advance booking ready for approval")
        else:
            # Conflict detected, escalate to admin
            request.resolution = 'pending'
            notify_admin("Manual resolution required for booking #X")
```

**Cron Schedule**:

```bash
*/15 * * * * cd /path/to/project && python manage.py process_advance_bookings
# Runs every 15 minutes
```

---

## Extension Request Flow (With Advance Booking)

**Modified flow with advance booking detection**

### Step 1: Customer Clicks "Extend"

```
Booking detail page → "Extend Rental" button → Extension modal opens
```

**System Actions (Modified `extension_modal()` view)**:

1. Check `can_extend()` method:

   ```python
   # Current checks:
   if booking.status != 'paid':
       return False
   if booking.car_instance.status != 'in_use':
       return False
   
   # NEW CHECK:
   advance_bookings = Booking.objects.filter(
       blocks_car_instance = booking.car_instance,
       is_advance_booking = True,
       status__in = ['pending_confirmation', 'pending', 'approved', 'paid']
   ).order_by('pickup_date')
   
   if advance_bookings.exists():
       earliest_advance = advance_bookings.first()
       max_extension_date = earliest_advance.pickup_date - timedelta(days=1)
       
       # Can extend, but only until day before advance booking
       return {
           'allowed': True,
           'max_date': max_extension_date,
           'reason': f'Advance booking exists from {earliest_advance.pickup_date}'
       }
   ```

**Modal Display**:

```
🔧 Extend Your Rental

Current return: December 12, 2025

⚠️ Note: This vehicle has an advance booking starting December 13.
You can extend up to December 12 only.

New return date: [Date Picker - max: Dec 12] 
                 ^^^^^^^^^^^^^^^^^^^^^^^^^^^^
                 Disabled dates: Dec 13 onwards

[Calculate Cost] [Cancel]
```

---

### Step 2: Customer Selects Extension Date

#### Scenario A: Extension Within Limit

```
Customer selects Dec 12 (before advance booking) → Can proceed
```

**System Actions**:

- Normal extension flow
- Calculate costs
- Create `BookingExtension` record
- Process payment

---

#### Scenario B: Extension Conflicts

```
Customer tries to select Dec 14 (after advance booking starts) → Blocked
```

**System Actions**:

1. Date picker prevents selection (disabled in UI)
2. If somehow bypassed (API call), backend validation:

   ```python
   if new_return_date >= earliest_advance_booking.pickup_date:
       return {
           'error': True,
           'message': 'Extension blocked by advance booking',
           'alternatives_available': True
       }
   ```

3. **Redirect to alternatives**:

   ```
   ❌ Extension Unavailable
   
   This vehicle has a confirmed advance booking starting December 13.
   
   ✅ Continue Your Journey:
   We found 3 similar vehicles available for your dates:
   
   • Toyota Camry (Upgrade) - ₱2,800/day [Book Now]
   • Honda Civic - ₱2,200/day [Book Now]
   • Nissan Sentra - ₱2,000/day [Book Now]
   
   Your current rental (Vios) will end on Dec 12 as scheduled.
   
   [Browse All Cars] [Contact Support]
   ```

4. **System queries**:

   ```sql
   SELECT * FROM rentals_car c
   JOIN rentals_carinstance ci ON c.id = ci.car_id
   WHERE c.category = 'sedan'  -- Same category
     AND ci.status = 'available'
     AND NOT EXISTS (
       SELECT 1 FROM bookings_booking b
       WHERE b.car_instance_id = ci.id
         AND b.status IN ('pending', 'approved', 'paid')
         AND b.pickup_date < '2025-12-15'  -- Customer's requested return
         AND b.return_date > '2025-12-13'   -- Customer's extension start
     )
   LIMIT 5;
   ```

---

## Admin Operations Flow

**Admin panel workflows for managing advance bookings**

### New Admin Tab: "Advance Bookings"

**Navigation**: Admin Panel → Bookings → Tab: "Advance Bookings"

**Display**:

```
╔════════════════════════════════════════════════════╗
║ ADVANCE BOOKINGS (3 Pending Confirmation)         ║
╠════════════════════════════════════════════════════╣
║ ID  | Car       | Customer    | Grace Ends | Actions ║
║ 145 | Vios      | John Doe    | 2h 34m     | [Details] [Confirm Now] ║
║ 148 | Civic     | Jane Smith  | 12h 05m    | [Details] [Resolve Conflict] ║
║ 150 | Camry     | Bob Lee     | 45h 12m    | [Details] [Cancel] ║
╚════════════════════════════════════════════════════╝
```

**Query**:

```sql
SELECT b.*, 
       c.name as car_name,
       u.username,
       abr.grace_period_ends,
       (abr.grace_period_ends - NOW()) as time_remaining
FROM bookings_booking b
JOIN bookings_advancebookingrequest abr ON b.id = abr.booking_id
JOIN auth_user u ON b.user_id = u.id
JOIN rentals_car c ON b.car_id = c.id
WHERE b.status = 'pending_confirmation'
ORDER BY abr.grace_period_ends ASC;
```

### New Admin Dashboard: "Instance Readiness"

**Display**:

```
╔═════════════════════════════════════════════════════════════════╗
║ URGENT PREPARATION (Advance Bookings in < 72h)                  ║
╠═════════════════════════════════════════════════════════════════╣
║ Car       | Instance | Status      | Pickup In | Action         ║
║ Vios      | ABC-123  | MAINTENANCE | 14h 20m   | [Mark Ready]   ║
║ Altis     | XYZ-789  | IN_USE      | 46h 10m   | [Monitor]      ║
╚═════════════════════════════════════════════════════════════════╝
```

```

---

### Admin Action: "Confirm Now" (Bypass Grace Period)

**Trigger**: Admin clicks "Confirm Now"

**Modal**:
```

⚠️ Bypass Grace Period

Are you sure you want to confirm this advance booking immediately?

This will:
• Skip the remaining grace period (2h 34m)
• Transition booking to PENDING status
• Notify Customer B
• Block extensions for the active rental

Reason (required): [Textbox]
Example: "Customer A contacted us to confirm return date"

[Confirm] [Cancel]

```

**System Actions**:
1. Validate admin permission
2. Update booking:
   ```python
   booking.status = 'pending'
   booking.grace_period_expires = None
   booking.save()
   ```

3. Update advance request:

   ```python
   request.resolution = 'confirmed'
   request.resolution_notes = f'Admin bypass: {reason}'
   request.admin_notified = True
   request.save()
   ```

4. Notifications:
   - Customer B: "Great news! Admin confirmed your booking early"
   - Active renter (Customer A): "Advance booking confirmed, no extensions allowed"
   - Admin log: "Admin John bypassed grace period for booking #145"

---

### Admin Action: "Resolve Conflict"

**Trigger**: Admin clicks "Resolve Conflict"

**Modal**:

```
🔧 Conflict Resolution - Booking #148

ACTIVE RENTAL:
• Booking #142 - Jane Smith
• Vehicle: Honda Civic (XYZ-789)
• Return: Dec 12, 2025
• Status: In Use (Paid)

ADVANCE BOOKING:
• Booking #148 - Bob Lee  
• Vehicle: Same (XYZ-789)
• Pickup: Dec 13, 2025
• Status: Pending Confirmation
• Grace Ends: 12h 5m

RESOLUTION OPTIONS:
○ Contact Customer A (Jane) to confirm return
○ Offer Customer B (Bob) an alternative vehicle
○ Cancel advance booking (refund if paid)
○ Extend grace period by 24 hours

Notes: [Textbox for admin notes]

[Save Resolution] [Cancel]
```

**System Actions** (depends on selection):

- If "Contact Customer A": Log action, send manual notification
- If "Offer alternative": Generate list of similar cars, send to Customer B
- If "Cancel": Update status to `CANCELED`, release blocked instance
- If "Extend grace": Update `grace_period_expires` + 24 hours

---

## Automated Background Processes

**Cron jobs and scheduled tasks**

### Cron Job 1: Process Expired Grace Periods

**File**: `bookings/management/commands/process_advance_bookings.py`

**Schedule**: Every 15 minutes

**Pseudocode**:

```python
class Command(BaseCommand):
    def handle(self):
        # Find expired grace periods
        expired = AdvanceBookingRequest.objects.filter(
            resolution='pending',
            grace_period_ends__lte=timezone.now()
        ).select_related('booking', 'conflicting_booking')
        
        confirmed = 0
        conflicts = 0
        
        for request in expired:
            with transaction.atomic():
                booking = Booking.objects.select_for_update().get(
                    id=request.booking_id
                )
                
                # Double-check status hasn't changed
                if booking.status != 'pending_confirmation':
                    continue
                
                # Check for conflicts
                if self.has_conflicts(booking):
                    conflicts += 1
                    self.escalate_to_admin(booking, request)
                    continue
                
                # Auto-confirm
                booking.status = 'pending'
                booking.save()
                
                request.resolution = 'confirmed'
                request.save()
                
                # Notify
                self.notify_customer(booking)
                self.notify_admin(booking)
                
                confirmed += 1
        
        self.stdout.write(
            f'Processed {confirmed} confirmations, {conflicts} conflicts'
        )
```

**Logs**:

```
[2025-12-03 13:00:15] INFO: Starting advance booking processor
[2025-12-03 13:00:16] INFO: Found 5 expired grace periods
[2025-12-03 13:00:17] SUCCESS: Confirmed booking #145 (John Doe)
[2025-12-03 13:00:18] SUCCESS: Confirmed booking #148 (Jane Smith)
[2025-12-03 13:00:19] WARNING: Conflict detected for booking #150 - escalating
[2025-12-03 13:00:20] INFO: Completed: 4 confirmed, 1 conflict
```

---

### Cron Job 2: Clean Up Stale Advance Bookings

**Schedule**: Daily at 2:00 AM

**Purpose**: Cancel advance bookings that weren't paid after confirmation

**Pseudocode**:

```python
# Find advance bookings that:
# - Status: PENDING (confirmed but not approved)
# - Created > 7 days ago
# - No payment made

stale_bookings = Booking.objects.filter(
    is_advance_booking=True,
    status='pending',
    created_at__lt=timezone.now() - timedelta(days=7)
)

for booking in stale_bookings:
    # Release blocked instance
    booking.blocks_car_instance = None
    booking.status = 'canceled'
    booking.save()
    
    # Notify customer
    notify('Your advance booking was auto-canceled due to inactivity')
```

---

## Conflict Resolution Scenarios

**Real-world examples with step-by-step resolution**

### Scenario 1: Happy Path - No Conflicts

**Timeline**:

```
Dec 1, 10:00 AM: Customer A picks up Vios (Return: Dec 12)
Dec 3, 2:00 PM:  Customer B creates advance booking (Pickup: Dec 13)
Dec 3, 2:00 PM:  Grace period starts (ends Dec 5, 2:00 PM)
Dec 5, 2:00 PM:  Grace period expires
Dec 5, 2:15 PM:  Cron job auto-confirms advance booking
Dec 6, 10:00 AM: Admin approves advance booking
Dec 7, 3:00 PM:  Customer B pays
Dec 12, 5:00 PM: Customer A returns Vios
Dec 13, 10:00 AM: Customer B picks up Vios
```

**Data Flow**:

1. Booking #142: Customer A, Status: PAID, Instance: IN_USE
2. Booking #145: Customer B, Status: PENDING_CONFIRMATION, blocks same instance
3. Grace period: 48 hours
4. No extension requested
5. Auto-confirmation: Booking #145 → PENDING
6. Admin approval → APPROVED
7. Payment → PAID
8. Return/Pickup sequence

**No conflicts, smooth transition**

---

### Scenario 2: Extension Request During Grace Period (Blocked)

**Timeline**:

```
Dec 1: Customer A picks up Vios (Return: Dec 12)
Dec 3: Customer B creates advance booking (Pickup: Dec 13, Grace ends: Dec 5)
Dec 4: Customer A tries to extend to Dec 15 ❌
```

**Resolution Steps**:

1. Customer A clicks "Extend Rental"
2. System checks:

   ```python
   can_extend() → {
       'allowed': False,
       'reason': 'Advance booking exists from Dec 13',
       'max_date': 'Dec 12',
       'alternatives': True
   }
   ```

3. Display block message with alternatives
4. Customer A books alternative car (Honda Civic Dec 13-15)
5. Advance booking proceeds normally
6. **Outcome**:
   - Customer A: Vios until Dec 12 + Civic Dec 13-15 (2 bookings)
   - Customer B: Vios Dec 13-20 (advance booking confirmed)
   - Revenue: Higher (two bookings instead of one extension)

---

### Scenario 3: Multiple Advance Bookings on Same Car

**Timeline**:

```
Dec 1: Customer A picks up Vios (Return: Dec 12)
Dec 3: Customer B books Dec 13-17 (Advance #1)
Dec 4: Customer C books Dec 18-22 (Advance #2)
```

**System Handling**:

1. Both advances accepted (different date ranges)
2. Booking #145 (Customer B): blocks instance for Dec 13-17
3. Booking #150 (Customer C): blocks same instance for Dec 18-22
4. Instance reservation queue:

   ```
   Dec 1-12:  Customer A (Active)
   Dec 13-17: Customer B (Advance #1)
   Dec 18-22: Customer C (Advance #2)
   ```

5. Grace periods handled separately
6. Both auto-confirm if no conflicts

**Database**:

```sql
-- Booking #142: Active
blocks_car_instance_id = 5, status = 'paid', dates = Dec 1-12

-- Booking #145: Advance #1
blocks_car_instance_id = 5, status = 'pending_confirmation', dates = Dec 13-17

-- Booking #150: Advance #2  
blocks_car_instance_id = 5, status = 'pending_confirmation', dates = Dec 18-22
```

**Validation**:

- When Customer B tries to extend beyond Dec 17 → Blocked by Customer C's advance booking
- When Customer A tries to extend beyond Dec 12 → Blocked by Customer B's advance booking

---

### Scenario 4: Admin Manual Intervention

**Timeline**:

```
Dec 1: Customer A picks up Vios (Return: Dec 12)
Dec 3: Customer B books advance Dec 13-20
Dec 4: Customer A calls support: "I need to extend to Dec 15"
```

**Resolution Steps**:

1. Admin receives call from Customer A
2. Admin opens "Advance Bookings" tab
3. Sees conflict: Booking #145 (Customer B)
4. Admin checks Customer B's flexibility:
   - Option 1: Call Customer B → Offer Toyota Camry (upgrade, same price)
   - Option 2: Call Customer B → Reschedule to Dec 16-23
5. Customer B accepts Camry upgrade
6. Admin actions:

   ```
   - Cancel Booking #145 (Vios advance)
   - Create Booking #152 (Camry Dec 13-20) for Customer B
   - Allow Customer A to extend Vios to Dec 15
   - Send notifications to both
   ```

7. **Outcome**:
   - Customer A: Extended as requested
   - Customer B: Upgraded car (happy)
   - Admin: Manual resolution logged

**Admin Log**:

```
[Admin: Sarah] Resolved conflict for Booking #145
- Original: Vios Dec 13-20 (Customer B)  
- New: Camry Dec 13-20 (Customer B)
- Reason: Active renter emergency extension
- Customer satisfaction: Both customers accommodated
```

---

## Key Metrics & Monitoring

**Dashboard metrics for system health**

### Advance Booking Metrics

- Total advance bookings created
- Grace period confirmation rate (should be > 90%)
- Average grace period duration before confirmation
- Conflict rate (should be < 5%)
- Manual admin interventions (should be < 10%)

### Revenue Impact

- Revenue from blocked extensions → new bookings
- Advance booking conversion rate (submission → payment)
- Average advance booking window (days ahead)

### Customer Satisfaction

- Advance booking cancellation rate
- Extension block → alternative booking rate
- Support ticket volume related to advance bookings

---

This operational flow covers the complete lifecycle from normal bookings through advance booking creation, grace period management, conflict resolution, and automated processes. All scenarios are based on real database queries and business logic from your existing codebase.
