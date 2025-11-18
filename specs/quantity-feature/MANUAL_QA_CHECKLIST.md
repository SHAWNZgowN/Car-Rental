# Manual QA Testing Checklist - Quantity Feature

**Version:** 1.0  
**Date:** November 13, 2025  
**Tester:** _____________  
**Environment:** ☐ Development ☐ Staging ☐ Production

---

## 📋 Pre-Testing Setup

### Database Verification
- [ ] Verify CarInstance table exists with correct schema
- [ ] Confirm car_instance foreign key exists in bookings table
- [ ] Check database indexes exist (status, car FK)
- [ ] Verify at least 2-3 car types have multiple instances

### Test Data Preparation
```sql
-- Verify test instances exist
SELECT car_id, COUNT(*) as instance_count 
FROM car_instance 
GROUP BY car_id;

-- Check status distribution
SELECT status, COUNT(*) 
FROM car_instance 
GROUP BY status;
```

Expected: At least one car with 2+ instances, mix of statuses

---

## 🔍 Section 1: Public Views & Customer Experience

### 1.1 Home Page - Car Listing

**Test:** Available car filtering
- [ ] Navigate to `/rentals/home/`
- [ ] Verify only cars with available instances are displayed
- [ ] Check "Available: N" badge shows correct count (not mileage)
- [ ] Verify cars with 0 available instances are hidden
- [ ] Test filtering by brand/category still works

**Test:** Availability display accuracy
- [ ] Create car with 3 instances (2 available, 1 in maintenance)
- [ ] Verify home page shows "Available: 2"
- [ ] Mark 1 more instance as booked
- [ ] Refresh page - should show "Available: 1"
- [ ] Mark all instances unavailable
- [ ] Refresh page - car should disappear from listing

**Expected Results:**
- ✅ Only cars with available instances displayed
- ✅ Availability count accurate in real-time
- ✅ No mileage/plate information shown (type-level only)

---

### 1.2 Booking Submission Flow

**Test:** Customer creates booking (no instance assigned yet)
- [ ] Click "Book Now" on any available car
- [ ] Complete booking form with valid dates
- [ ] Verify booking summary shows car type info only
- [ ] Submit booking
- [ ] Check booking status is "PENDING"
- [ ] Verify `car_instance` field is NULL in database

**Test:** Booking displays correct car type information
- [ ] View booking in "My Bookings" page
- [ ] Verify car name, brand, image displayed
- [ ] Verify daily rate and total price correct
- [ ] Confirm no plate number shown (not yet assigned)

**Expected Results:**
- ✅ Booking created successfully with PENDING status
- ✅ Car type information displayed, no instance details yet
- ✅ No errors during submission

---

## 🛠️ Section 2: Admin Panel - Booking Management

### 2.1 Booking Approval Workflow

**Test:** View pending bookings
- [ ] Login as staff user (`/admin-panel/login/`)
- [ ] Navigate to bookings management
- [ ] Verify "Bookings" tab shows pending bookings
- [ ] Click on a pending booking card
- [ ] Modal opens with booking details

**Test:** Approve booking with instance assignment
- [ ] In booking detail modal, verify instance dropdown visible
- [ ] Dropdown shows only available instances for that car type
- [ ] Select an available instance from dropdown
- [ ] Click "Approve Booking"
- [ ] Success message appears
- [ ] Modal closes, booking card moves to "Pickups" tab

**Test:** Verify instance assignment in database
```python
booking = Booking.objects.get(id=XXX)
print(f"Status: {booking.status}")  # Should be APPROVED
print(f"Instance: {booking.car_instance}")  # Should show CarInstance object
print(f"Plate: {booking.car_instance.plate_number}")  # Should show plate

instance = booking.car_instance
print(f"Instance status: {instance.status}")  # Should be BOOKED
```

**Expected Results:**
- ✅ Instance dropdown shows only available instances
- ✅ Booking status changes to APPROVED
- ✅ car_instance foreign key populated
- ✅ Instance status changes to BOOKED
- ✅ Instance no longer appears in dropdown for other bookings

---

### 2.2 Pickup → In Use Workflow

**Test:** Mark booking as picked up
- [ ] Navigate to "Pickups" tab in booking management
- [ ] Find an approved booking with assigned instance
- [ ] Click on booking card to open modal
- [ ] Verify plate number badge visible in modal
- [ ] Click "Mark as Picked Up" button
- [ ] Booking moves to "Returns" tab
- [ ] Success message appears

**Test:** Verify instance status changes to IN_USE
```python
booking = Booking.objects.get(id=XXX)
print(f"Status: {booking.status}")  # Should be PICKED_UP

instance = booking.car_instance
print(f"Instance status: {instance.status}")  # Should be IN_USE
```

**Expected Results:**
- ✅ Booking status changes to PICKED_UP
- ✅ Instance status changes to IN_USE
- ✅ Booking visible in "Returns" tab
- ✅ Plate number visible in booking details

---

### 2.3 Return → Completed Workflow

**Test:** Mark booking as returned
- [ ] Navigate to "Returns" tab
- [ ] Find a picked-up booking
- [ ] Click to open modal
- [ ] Click "Mark as Returned"
- [ ] Booking moves to "Completed" tab

**Test:** Verify instance becomes available again
```python
booking = Booking.objects.get(id=XXX)
print(f"Status: {booking.status}")  # Should be RETURNED

instance = booking.car_instance
print(f"Instance status: {instance.status}")  # Should be AVAILABLE
```

**Test:** Complete the booking
- [ ] In "Completed" tab, find returned booking
- [ ] Click "Mark as Completed"
- [ ] Booking marked as inactive (is_active=False)
- [ ] Status changes to COMPLETED

**Expected Results:**
- ✅ Instance status changes to AVAILABLE after return
- ✅ Instance can be assigned to new bookings
- ✅ Booking workflow completes successfully
- ✅ No errors or orphaned states

---

### 2.4 Cancellation Workflow

**Test:** Cancel approved booking (before pickup)
- [ ] Find an approved booking with assigned instance
- [ ] Note the assigned plate number
- [ ] Click "Cancel Booking" in modal
- [ ] Confirm cancellation
- [ ] Booking status changes to CANCELLED
- [ ] Booking disappears from active tabs

**Test:** Verify instance released on cancellation
```python
booking = Booking.objects.get(id=XXX)
print(f"Status: {booking.status}")  # Should be CANCELLED
print(f"Is active: {booking.is_active}")  # Should be False

instance = booking.car_instance
print(f"Instance status: {instance.status}")  # Should be AVAILABLE
```

**Test:** Verify instance is available for new bookings
- [ ] Go back to instance dropdown in another booking
- [ ] Verify the released instance now appears as available
- [ ] Assign it to a different booking successfully

**Expected Results:**
- ✅ Booking cancelled successfully
- ✅ Instance status reverted to AVAILABLE
- ✅ Instance available for reassignment immediately
- ✅ No orphaned bookings or locked instances

---

### 2.5 Decline Booking (Pending)

**Test:** Decline pending booking (no instance assigned)
- [ ] Find a pending booking (no instance yet)
- [ ] Click "Decline Booking"
- [ ] Enter decline reason in modal
- [ ] Submit decline
- [ ] Booking status changes to DECLINED
- [ ] Booking marked inactive

**Test:** Verify no instance was locked
```python
booking = Booking.objects.get(id=XXX)
print(f"Status: {booking.status}")  # Should be DECLINED
print(f"Instance: {booking.car_instance}")  # Should be None
print(f"Decline reason: {booking.decline_reason}")
```

**Expected Results:**
- ✅ Booking declined without affecting any instances
- ✅ Decline reason stored
- ✅ No instances affected

---

## 📊 Section 3: Admin Panel - Car & Instance Management

### 3.1 Car Instances List View

**Test:** Access instances for a car
- [ ] Navigate to admin panel cars page
- [ ] Click on any car card
- [ ] Click "Manage Instances" button (or similar)
- [ ] Instances list page loads

**Test:** Verify instances display
- [ ] Grid shows all instances for that car
- [ ] Each card shows: plate number, mileage, status
- [ ] Status badge shows correct color:
  - Green = Available
  - Yellow = Booked
  - Blue = In Use
  - Red = Maintenance
- [ ] Current booking link visible if assigned

**Test:** Toggle instance status
- [ ] Find an available instance
- [ ] Click "Mark as Maintenance"
- [ ] Status badge changes to red
- [ ] Success message appears
- [ ] Verify instance no longer available for bookings

**Test:** Restore instance from maintenance
- [ ] Click "Mark as Available"
- [ ] Status badge changes to green
- [ ] Instance now appears in booking approval dropdowns

**Expected Results:**
- ✅ All instances listed correctly
- ✅ Status badges accurate and color-coded
- ✅ Status toggles work without page reload
- ✅ Changes reflect immediately in booking approvals

---

### 3.2 Django Admin - CarInstance Management

**Test:** Access Django admin
- [ ] Navigate to `/admin/`
- [ ] Login as superuser
- [ ] Click "Car instances" in sidebar

**Test:** List display
- [ ] Verify columns: Plate, Car, Status, Mileage, Booking Link, Updated
- [ ] Status badges displayed with colors
- [ ] Mileage formatted with commas
- [ ] Booking link clickable (if assigned)

**Test:** Filter and search
- [ ] Use status filter (Available, Booked, In Use, Maintenance)
- [ ] Filter results update correctly
- [ ] Search by plate number
- [ ] Search by car name

**Test:** Edit instance
- [ ] Click on any instance
- [ ] Edit mileage value
- [ ] Change status
- [ ] Save changes
- [ ] Verify changes reflected in list view

**Expected Results:**
- ✅ Django admin fully functional for instances
- ✅ Filters and search work correctly
- ✅ All fields editable
- ✅ Status changes saved properly

---

## 📄 Section 4: Reports & Exports

### 4.1 Excel Export with Instance Data

**Test:** Export bookings to Excel
- [ ] Navigate to admin reports page
- [ ] Click "Export to Excel" button
- [ ] File downloads successfully
- [ ] Open file in Excel/LibreOffice

**Test:** Verify "Assigned Vehicle" column
- [ ] Column J shows "Assigned Vehicle"
- [ ] Approved bookings show plate number (e.g., "ABC1234")
- [ ] Pending bookings show "Not Assigned"
- [ ] Cancelled bookings show plate (if was assigned before cancel)

**Test:** Verify other columns
- [ ] Columns A-I: User, Car, Dates, Status, Location, Payment
- [ ] Columns K-N: Prices (daily rate, total, fees, grand total)
- [ ] Currency cells formatted as ₱XX,XXX.XX
- [ ] All data aligned correctly

**Expected Results:**
- ✅ Excel export downloads successfully
- ✅ "Assigned Vehicle" column displays plate numbers
- ✅ Pending bookings show "Not Assigned"
- ✅ Currency formatting preserved
- ✅ No column misalignments

---

### 4.2 Reports Dashboard

**Test:** Admin report overview
- [ ] Navigate to admin reports page
- [ ] Verify booking statistics display
- [ ] Revenue charts load correctly
- [ ] Recent bookings list includes instance info

**Test:** Filter by date range
- [ ] Select custom date range
- [ ] Apply filter
- [ ] Verify bookings filtered correctly
- [ ] Export filtered results to Excel
- [ ] Verify only filtered bookings in export

**Expected Results:**
- ✅ Reports load without errors
- ✅ Instance information visible where assigned
- ✅ Filters work correctly
- ✅ Exports respect filters

---

## ⚡ Section 5: Performance & Edge Cases

### 5.1 Concurrency Testing

**Test:** Simultaneous booking approvals
- [ ] Open two browser tabs/windows as staff
- [ ] Load same pending booking in both
- [ ] In Tab 1: Select instance ABC1234, but don't submit yet
- [ ] In Tab 2: Select same instance ABC1234, approve
- [ ] In Tab 1: Try to approve (should fail gracefully)

**Expected Results:**
- ✅ Only one approval succeeds
- ✅ Second attempt shows error: "Instance no longer available"
- ✅ No double-booking of same instance

---

### 5.2 Zero Available Instances

**Test:** Car with no available instances
- [ ] Mark all instances of a car as booked/maintenance
- [ ] Refresh home page
- [ ] Verify car no longer displayed
- [ ] Try to create booking via direct URL (if possible)
- [ ] Should show error or redirect

**Test:** Approve booking when no instances available
- [ ] Create pending booking
- [ ] Mark all instances as booked
- [ ] Try to approve booking
- [ ] Dropdown should be empty or show error
- [ ] Unable to complete approval

**Expected Results:**
- ✅ Cars with 0 available instances hidden from public
- ✅ Cannot approve bookings without available instances
- ✅ Graceful error messages

---

### 5.3 Database Integrity

**Test:** Orphaned instances check
```sql
-- Find instances not linked to any car
SELECT * FROM car_instance 
WHERE car_id NOT IN (SELECT id FROM rentals_car);

-- Should return 0 rows
```

**Test:** Bookings without valid instances
```sql
-- Find bookings with invalid instance references
SELECT b.id, b.status, b.car_instance_id 
FROM bookings_booking b
LEFT JOIN car_instance ci ON b.car_instance_id = ci.id
WHERE b.car_instance_id IS NOT NULL 
  AND ci.id IS NULL;

-- Should return 0 rows
```

**Test:** Status consistency
```sql
-- Find instances marked BOOKED but no active booking
SELECT ci.* FROM car_instance ci
WHERE ci.status = 'booked'
  AND NOT EXISTS (
    SELECT 1 FROM bookings_booking b 
    WHERE b.car_instance_id = ci.id 
      AND b.status IN ('approved', 'picked_up')
      AND b.is_active = TRUE
  );

-- Should return 0 rows (or minimal acceptable)
```

**Expected Results:**
- ✅ No orphaned instances
- ✅ No invalid foreign key references
- ✅ Status consistency maintained

---

### 5.4 Performance Testing

**Test:** Page load times
- [ ] Home page with 50+ cars: < 500ms
- [ ] Booking list with 100+ bookings: < 800ms
- [ ] Instance management page: < 400ms
- [ ] Excel export (500 bookings): < 3 seconds

**Test:** Query counts (Django Debug Toolbar)
- [ ] Home page: ≤ 5 queries (with select_related)
- [ ] Booking list: ≤ 3 queries per tab
- [ ] Booking detail modal: ≤ 2 queries
- [ ] Instance dropdown: 1 query

**Expected Results:**
- ✅ All pages load within acceptable time
- ✅ No N+1 query problems
- ✅ select_related optimizations working

---

## 🎯 Section 6: Regression Testing

### 6.1 Existing Features Still Work

**Test:** User registration and login
- [ ] Register new user account
- [ ] Login successfully
- [ ] Profile page loads

**Test:** Driver service booking
- [ ] Create booking with driver option
- [ ] Verify driver fee calculated correctly
- [ ] Approve and complete workflow

**Test:** Payment processing (if enabled)
- [ ] Create booking with payment
- [ ] Process payment via PayMongo
- [ ] Verify payment recorded correctly

**Test:** Penalty management
- [ ] Add penalty to a completed booking
- [ ] Verify penalty amount displays
- [ ] Mark penalty as paid

**Expected Results:**
- ✅ All existing features still functional
- ✅ No regressions introduced
- ✅ Payment/penalty flows unaffected

---

### 6.2 User Experience Consistency

**Test:** UI/UX elements
- [ ] Navigation menus work
- [ ] Buttons styled consistently
- [ ] Modals open/close properly
- [ ] Toast messages display
- [ ] Loading indicators show during operations

**Test:** Mobile responsiveness
- [ ] Home page responsive on mobile
- [ ] Booking flow works on mobile
- [ ] Admin panel usable on tablet
- [ ] Instance management accessible on mobile

**Expected Results:**
- ✅ UI consistent across all pages
- ✅ Mobile experience acceptable
- ✅ No layout breaks or glitches

---

## 📋 Final Checklist - Sign Off

### Code Quality
- [ ] No console errors in browser
- [ ] No Python exceptions in server logs
- [ ] All automated tests pass (`python manage.py test`)
- [ ] No database warnings or errors

### Functionality
- [ ] All user workflows complete successfully
- [ ] All admin workflows complete successfully
- [ ] Instance assignment logic works correctly
- [ ] Status transitions follow state machine

### Performance
- [ ] Page load times acceptable
- [ ] Query counts optimized
- [ ] No memory leaks or crashes
- [ ] Excel exports complete within timeout

### Documentation
- [ ] README updated with instance feature
- [ ] API documentation current (if applicable)
- [ ] Admin user guide includes instance management
- [ ] Database schema documented

---

## 🐛 Issues Found

| # | Page/Feature | Issue Description | Severity | Status |
|---|--------------|-------------------|----------|--------|
| 1 |              |                   | High/Med/Low | Open/Fixed |
| 2 |              |                   |          |        |
| 3 |              |                   |          |        |

---

## ✅ Sign-Off

**Tester Name:** _______________________  
**Date Completed:** _______________________  
**Result:** ☐ PASS ☐ FAIL ☐ PASS WITH ISSUES  

**Notes:**
_____________________________________________________________________
_____________________________________________________________________
_____________________________________________________________________

**Approved By:** _______________________  
**Date:** _______________________

---

**End of QA Checklist**
