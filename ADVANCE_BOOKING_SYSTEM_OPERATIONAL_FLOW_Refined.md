# Refined Operational Flow: Advance Booking & Grace Period

## 1. User Journey: The Advance Booking

### Phase A: Discovery

1. **User (Customer B)** searches for "Toyota Vios" for dates *Dec 15 - Dec 20*.
2. System Checks:
   - `get_available_count_for_dates()` returns 0 (All Vios are driving).
   - `get_advance_booking_availability()` returns 1 instance (Plate ABC 123) which returns on *Dec 12*.
   - **Turnaround Check**: Dec 12 Return + 24h Buffer = Dec 13 availability.
   - User Request (Dec 15) > Dec 13. **Result: Eligible.**
3. **UI Response**:
   - Card displays: **"Available for Advance Booking"** (Orange Badge).
   - Tooltip: "This car is currently on the road. Earliest avail: Dec 13 (includes cleaning time)."

### Phase B: Booking

1. Customer B clicks "Book Now".
2. **Modal Pop-up**:
   - Header: "Advance Booking Request"
   - Body: "This car is currently rented. We will secure this specific car for you. The current renter will be notified to confirm their return."
   - Action: "Proceed to Checkout".
3. Customer B completes payment/submission.
4. **System Action**:
   - Creates Booking (`status='pending_confirmation'`).
   - Sets `blocks_car_instance = ABC 123`.
   - Starts 48h Grace Period Timer.
   - Sends Notification to **Customer A** (Active Renter of ABC 123).

---

## 2. User Journey: The Active Renter (Customer A)

### Phase A: Notification

1. Customer A receives SMS/App Notification:
   > "Hi! Good news, your Toyota Vios is in high demand. Someone has requested to book it starting Dec 15. Please confirm your return date of Dec 12."
2. **In-App Action**:
   - Notification links to "My Booking".
   - Two buttons appear:
     - [Confirm Return on Dec 12] -> **Bonus/Karma Points?**
     - [Request Extension] -> **Conflict Check**

### Phase B: Conflict Resolution (Extension Attempt)

*Scenario: Customer A wants to extend to Dec 16 (Overlapping!)*

1. Customer A clicks "Request Extension".
2. Selects New Date: Dec 16.
3. System Checks `can_extend()`:
   - Finds `blocks_car_instance` for Customer B starting Dec 15.
   - **Result**: BLOCKED.
4. **UI Response**:
   - "This specific car is reserved starting Dec 15."
   - "Would you like to switch to a **Honda City** for the remaining days?" (Upsell/Cross-sell).
   - Or "Please contact support for assistance."

---

## 3. System Process: The Grace Period

### Timer Logic

- **Duration**: 48 Hours from Booking Submission.
- **Expiry Event**:
  - If Customer A *has not* extended -> System assumes Return Date is valid.
  - **Auto-Confirm**:
    - Booking Status: `pending_confirmation` -> `pending` (Ready for Admin Approval).
    - Customer B notified: "Your car is secured."

# Refined Operational Flow: Advance Booking & Grace Period

## 1. User Journey: The Advance Booking

### Phase A: Discovery

1. **User (Customer B)** searches for "Toyota Vios" for dates *Dec 15 - Dec 20*.
2. System Checks:
   - `get_available_count_for_dates()` returns 0 (All Vios are driving).
   - `get_advance_booking_availability()` returns 1 instance (Plate ABC 123) which returns on *Dec 12*.
   - **Turnaround Check**: Dec 12 Return + 24h Buffer = Dec 13 availability.
   - User Request (Dec 15) > Dec 13. **Result: Eligible.**
3. **UI Response**:
   - Card displays: **"Available for Advance Booking"** (Orange Badge).
   - Tooltip: "This car is currently on the road. Earliest avail: Dec 13 (includes cleaning time)."

### Phase B: Booking

1. Customer B clicks "Book Now".
2. **Modal Pop-up**:
   - Header: "Advance Booking Request"
   - Body: "This car is currently rented. We will secure this specific car for you. The current renter will be notified to confirm their return."
   - Action: "Proceed to Checkout".
3. Customer B completes payment/submission.
4. **System Action**:
   - Creates Booking (`status='pending_confirmation'`).
   - Sets `blocks_car_instance = ABC 123`.
   - Starts 48h Grace Period Timer.
   - Sends Notification to **Customer A** (Active Renter of ABC 123).

---

## 2. User Journey: The Active Renter (Customer A)

### Phase A: Notification

1. Customer A receives SMS/App Notification:
   > "Hi! Good news, your Toyota Vios is in high demand. Someone has requested to book it starting Dec 15. Please confirm your return date of Dec 12."
2. **In-App Action**:
   - Notification links to "My Booking".
   - Two buttons appear:
     - [Confirm Return on Dec 12] -> **Bonus/Karma Points?**
     - [Request Extension] -> **Conflict Check**

### Phase B: Conflict Resolution (Extension Attempt)

*Scenario: Customer A wants to extend to Dec 16 (Overlapping!)*

1. Customer A clicks "Request Extension".
2. Selects New Date: Dec 16.
3. System Checks `can_extend()`:
   - Finds `blocks_car_instance` for Customer B starting Dec 15.
   - **Result**: BLOCKED.
4. **UI Response**:
   - "This specific car is reserved starting Dec 15."
   - "Would you like to switch to a **Honda City** for the remaining days?" (Upsell/Cross-sell).
   - Or "Please contact support for assistance."

---

## 3. System Process: The Grace Period

### Timer Logic

- **Duration**: 48 Hours from Booking Submission.
- **Expiry Event**:
  - If Customer A *has not* extended -> System assumes Return Date is valid.
  - **Auto-Confirm**:
    - Booking Status: `pending_confirmation` -> `pending` (Ready for Admin Approval).
    - Customer B notified: "Your car is secured."

### Admin Override (Manual Intervention)

- Admin can view "Advance Bookings" tab.
- Can click "Force Confirm" to bypass grace period immediately (e.g., if they spoke to Customer A on the phone).

---

## 4. Operational Edge Case: Maintenance Handoff

### Scenario: Car Returned & Sent to Maintenance

**Context**: Customer A returns car. Staff marks it as `MAINTENANCE` (e.g., for deep cleaning or repair). Customer B is scheduled to pick up in 24 hours.

1. **System Status**:
   - Car Instance: `MAINTENANCE`
   - Customer B Booking: `CONFIRMED` (blocked_by_instance = Car)
   - **Protection**: The system *prevents* any other user from booking this car because `blocks_car_instance` is still active for B's dates.

2. **The "Happy Path" (Routine)**:
   - Staff finishes cleaning in 4 hours.
   - Staff marks car `AVAILABLE`.
   - Car sits `AVAILABLE` until Customer B arrives.
   - **Result**: Success.

3. **The "Sad Path" (Prolonged Issue)**:
   - Maintenance discovers a major engine issue.
   - Car cannot be ready for Customer B.
   - **Safeguard**: "Urgent Attention" Dashboard Widget.
     - **Logic**: IF `instance.status == MAINTENANCE` AND `next_booking_pickup < NOW + 24H`.
     - **Alert**: "⚠️ Car [Plate] is in MAINTENANCE but due for Booking #[ID] in 12 hours!"
   - **Action**: Admin looks for swap/upgrade immediately.

---

## 5. Technical Flow: Concurrency & Locks

1. **Week 1**: Deploy Models & Internal Logic (Hidden).
   - Verify `can_extend` logic with unit tests.
2. **Week 2**: Deploy Admin View.
   - Staff can see "Shadow" advance slots if manually created.
3. **Week 3**: Enable Frontend (Beta).
   - "Advance Booking" badge appears for selected users/cars.
4. **Week 4**: Full Rollout.
