# Council PRD: Bookings Backend Reorganization

**Council Date**: 2026-03-03  
**Personas**: Systems Architect (`/backend`)  
**Moderator**: Council Orchestrator  

---

## Executive Summary

The `bookings/` Django app has grown into an unstructured monolith — a single **2,442-line `views.py`** containing 33+ functions spanning 5 distinct domains. This PRD defines a **6-phase, zero-downtime refactoring** that reorganizes the backend logic into a Clean Architecture structure with proper service layers, modular helpers, and thin view controllers.

**Core constraint**: Every existing function is preserved. No models, templates, URL names, or frontend behavior will change.

---

## Out of Scope (Non-Goals)

- ❌ Model/schema changes (no new migrations)
- ❌ Template modifications (zero frontend impact)
- ❌ New features or business logic changes
- ❌ Admin panel changes (`admin.py` stays untouched)
- ❌ Test rewriting (existing tests remain, new tests added incrementally)
- ❌ Performance optimization (structural change only)

---

## Current State Audit

### File Inventory

| File | Lines | Responsibility |
|------|-------|----------------|
| `views.py` | 2,442 | God object: booking flow, payments, extensions, webhooks, APIs |
| `models.py` | 770 | 6 models: Booking, Payment, PickupLocation, Penalty, BookingExtension, AdvanceBookingRequest |
| `helpers.py` | 544 | Mixed helpers: availability, pricing, cancellation, receipts, validation |
| `admin.py` | 730 | BookingAdmin, PaymentAdmin, PickupLocationAdmin |
| `services/advance_booking_service.py` | 311 | Advance booking logic (already extracted) |
| `services/paymongo_service.py` | 389 | PayMongo API client (well-isolated) |
| `signals.py` | 70 | Auto-verify user on completed booking |
| `tests.py` | 720 | Unit tests for models and helpers |
| `urls.py` | 45 | URL routing |

### Architectural Violations Found

#### 1. God Object — `views.py` mixes 5 domains

```
Booking Flow:     booking, booking_list, booking_step_1, booking_step_2, submit_booking, cancel_booking, checkout
Payments:         create_payment_intent, attach_payment_method, payment_success
Extensions:       extension_modal, user_booking_extensions, check_extension_feasibility, request_extension,
                  create_extension_payment_intent, finalize_extension, extension_payment_success
Webhooks:         paymongo_webhook, _handle_payment_paid, _handle_payment_failed
API/Modals:       get_occupied_dates, get_extension_limit, user_booking_detail_modal, 
                  user_declined_booking_modal, view_booking_receipt, locate_return
```

#### 2. Duplicated Driver Fee Calculation (5 locations)

The weekday/weekend driver fee breakdown is copied in:

- [models.py:217-231](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/models.py#L217-L231) — `Booking.save()`
- [views.py:148-163](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/views.py#L148-L163) — `checkout()`
- [views.py:1259-1275](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/views.py#L1259-L1275) — `payment_success()`
- [views.py:1449-1466](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/views.py#L1449-L1466) — `view_booking_receipt()`
- [views.py:1697-1719](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/views.py#L1697-L1719) — `request_extension()`

#### 3. Mega-Function — `submit_booking()` is 301 lines

[views.py:633-934](file:///c:/Users/Shawn/OneDrive/Desktop/Car-Rental/bookings/views.py#L633-L934) handles session parsing, validation, profile updates, file uploads, booking creation, advance booking shadow locking, notification creation, and session cleanup — all in one function.

#### 4. Business Logic in Views

`check_extension_feasibility()` (92 lines of pure business logic) lives in `views.py` instead of a service layer.

#### 5. Scattered Notification Creation

Admin notifications are created inline in 6+ view functions with inconsistent message formats and link structures.

#### 6. Inline Imports

15+ lazy imports scattered through `views.py` instead of top-level declarations.

---

## Architectural Constraints

### Target Structure

```
bookings/
├── models.py                         # UNCHANGED
├── admin.py                          # UNCHANGED  
├── signals.py                        # UNCHANGED
├── apps.py                           # UNCHANGED
├── tests.py                          # UNCHANGED (expanded later)
│
├── services/                         # SERVICE LAYER
│   ├── __init__.py                   # Re-exports
│   ├── booking_service.py            # [NEW] Booking creation, cancellation logic
│   ├── payment_service.py            # [NEW] Payment intent lifecycle  
│   ├── extension_service.py          # [NEW] Extension feasibility + finalization
│   ├── notification_service.py       # [NEW] Centralized notification dispatch
│   ├── advance_booking_service.py    # EXISTING (minor import fix)
│   └── paymongo_service.py           # EXISTING (UNCHANGED)
│
├── helpers/                          # PURE UTILITIES (from helpers.py)
│   ├── __init__.py                   # Re-exports all originals
│   ├── availability.py               # [NEW] find_available_instance, check_driver_availability
│   ├── pricing.py                    # [NEW] calculate_booking_costs, driver fee breakdown
│   ├── validation.py                 # [NEW] validate_ph_phone, validate_name, format_ph_phone_display
│   ├── receipt.py                    # [NEW] generate_receipt_for_booking
│   └── cancellation.py              # [NEW] cancel_booking_logic, check_and_cancel_expired_bookings
│
├── views/                            # THIN CONTROLLERS
│   ├── __init__.py                   # Re-exports ALL view functions (preserves urls.py contract)
│   ├── booking_views.py              # [NEW] Core booking flow views
│   ├── payment_views.py              # [NEW] Payment views
│   ├── extension_views.py            # [NEW] Extension views  
│   ├── webhook_views.py              # [NEW] Webhook handler
│   └── api_views.py                  # [NEW] API endpoints + modal views
│
├── helpers.py                        # KEPT as compatibility shim (re-exports from helpers/)
├── urls.py                           # UPDATED (import path only)
└── templates/...                     # UNCHANGED
```

### Dependency Rule

```
views/ → services/ → helpers/ → models.py
  ↓          ↓           ↓
(HTTP)    (Business)   (Pure)     (Domain)
```

Views **never** import from models directly for business operations — they call services. Services orchestrate helpers and models. Helpers are stateless pure functions.

### Backward Compatibility Contract

| Contract | Guarantee |
|----------|-----------|
| URL names | All `name=` values in `urls.py` remain identical |
| View signatures | All function signatures `(request, ...)` remain identical |
| Template paths | No template file is moved or renamed |
| Model API | No field, method, or property changes |
| `helpers.py` imports | Old `from .helpers import X` continues to work via shim |
| `services/__init__.py` | `from .services import AdvanceBookingService` continues to work |

---

## Security & QA Mandates

1. **All `@csrf_exempt` decorators preserved** on payment endpoints (required by PayMongo flow).
2. **All `@login_required` decorators preserved** — no auth regression.
3. **All `@require_POST` decorators preserved** — no method-change regression.
4. **All `transaction.atomic()` blocks preserved** — no ACID regression.
5. **All `select_for_update()` locks preserved** — no concurrency regression.
6. **Existing `tests.py` must pass after every phase** — verified by `python manage.py test bookings`.

---

## Phased Execution Plan

> [!IMPORTANT]
> Each phase produces a **fully working state** with zero errors. Existing tests must pass after each phase. Phases are designed to fit within ~800 lines of net code change (~32K tokens for Gemini 2.0 Flash).

---

### Phase 1: Extract `helpers/` Package from `helpers.py`

**Goal**: Split the monolithic `helpers.py` (544 lines) into a proper package while keeping the old import path working.

**Estimated size**: ~600 lines (5 new files + 1 shim)

#### Steps

1. Create `bookings/helpers/` directory with `__init__.py`
2. Move functions into domain-specific modules:
   - `availability.py` ← `find_available_instance`, `assign_car_instance_to_booking`, `check_driver_availability`
   - `pricing.py` ← `calculate_booking_costs`
   - `cancellation.py` ← `cancel_booking_logic`, `check_and_cancel_expired_bookings`
   - `receipt.py` ← `generate_receipt_for_booking`
   - `validation.py` ← `validate_ph_phone`, `validate_name`, `format_ph_phone_display`
3. Convert old `helpers.py` into a **compatibility shim** that re-exports everything:

   ```python
   # bookings/helpers.py (shim — preserves all existing imports)
   from .helpers.availability import find_available_instance, assign_car_instance_to_booking, check_driver_availability
   from .helpers.pricing import calculate_booking_costs
   from .helpers.cancellation import cancel_booking_logic, check_and_cancel_expired_bookings
   from .helpers.receipt import generate_receipt_for_booking
   from .helpers.validation import validate_ph_phone, validate_name, format_ph_phone_display
   ```

#### Output Verification

- `python manage.py test bookings` — all existing tests pass
- `python manage.py check` — no Django system check errors
- All imports from `bookings.helpers` still resolve

---

### Phase 2: Create `notification_service.py` & `pricing.py` DRY Helper

**Goal**: Centralize the 2 most duplicated patterns — notifications and driver fee calculations.

**Estimated size**: ~250 lines (2 new files)

#### Steps

1. Create `bookings/services/notification_service.py`:
   - `notify_admins_new_booking(booking)` — replaces inline notification in `submit_booking()`
   - `notify_admins_cancellation(booking)` — replaces inline notification in `cancel_booking()`
   - `notify_admins_payment(booking)` — replaces inline notification in `payment_success()`
   - `notify_admins_extension(booking, extension)` — replaces inline notification in `finalize_extension()`
   - `notify_customer_advance_booking_ready(advance_booking)` — replaces inline notification in `wake_up_advance_booking()`

2. Create `get_driver_fee_context(booking)` in `helpers/pricing.py`:
   - Returns `{'weekday_days', 'weekend_days', 'driver_weekday_rate', 'driver_weekend_rate'}` dict
   - Single source of truth for the 5 duplicated blocks

3. Update `services/__init__.py` to export `NotificationService`

#### Output Verification

- `python manage.py test bookings` — all existing tests pass
- No view is modified yet — services exist but are not wired in

---

### Phase 3: Create `extension_service.py` & `payment_service.py`

**Goal**: Extract business logic functions from `views.py` into proper service modules.

**Estimated size**: ~400 lines (2 new files)

#### Steps

1. Create `bookings/services/extension_service.py`:
   - Move `check_extension_feasibility(booking, new_return_date)` from views.py (lines 1558-1649)
   - Move `finalize_extension(extension_id, payment_intent_id)` from views.py (lines 1825-1896)
   - These are pure business logic with zero HTTP dependency

2. Create `bookings/services/payment_service.py`:
   - `create_booking_payment_intent(booking, user)` — extracted from `create_payment_intent()` view
   - `process_payment_success(payment_intent_id)` — extracted from `payment_success()` view
   - `handle_webhook_payment_paid(payment_intent_id, payment_attributes)` — from `_handle_payment_paid()`
   - `handle_webhook_payment_failed(payment_intent_id, payment_attributes)` — from `_handle_payment_failed()`

3. Update `services/__init__.py` to export new services

#### Output Verification

- `python manage.py test bookings` — all existing tests pass
- Services exist standalone — not yet wired into views

---

### Phase 4: Create `booking_service.py`

**Goal**: Extract the core booking creation and cancellation logic from the 301-line `submit_booking()` view.

**Estimated size**: ~350 lines (1 new file)

#### Steps

1. Create `bookings/services/booking_service.py`:
   - `validate_booking_session(session_data)` → returns parsed/validated booking details or raises
   - `create_standard_booking(user, car, booking_data, profile, files)` → handles the standard booking path
   - `create_advance_booking_from_view(user, car, booking_data, profile, files)` → handles the advance path
   - `cancel_user_booking(booking, user)` → orchestrates cancellation with notifications
   - Each function calls into `helpers/` and existing services, never touching HTTP

2. Update `services/__init__.py`

#### Output Verification

- `python manage.py test bookings` — all existing tests pass
- Service exists standalone — not yet wired into views

---

### Phase 5: Split `views.py` into `views/` Package

**Goal**: Decompose the 2,442-line `views.py` into 5 focused modules while preserving every function signature.

**Estimated size**: ~2,500 lines (5 new files + `__init__.py`, net neutral — it's a move, not creation)

#### Steps

1. Create `bookings/views/` directory
2. Create `bookings/views/__init__.py` that re-exports ALL view functions:

   ```python
   from .booking_views import booking, booking_list, booking_step_1, booking_step_2, submit_booking, cancel_booking, checkout
   from .payment_views import create_payment_intent, attach_payment_method, payment_success
   from .extension_views import extension_modal, user_booking_extensions, request_extension, create_extension_payment_intent, extension_payment_success
   from .webhook_views import paymongo_webhook
   from .api_views import get_occupied_dates, get_extension_limit, user_booking_detail_modal, user_declined_booking_modal, view_booking_receipt, locate_return
   ```

3. Split views into domain modules:

   | Module | Functions | Lines (approx) |
   |--------|-----------|-----------------|
   | `booking_views.py` | `booking`, `booking_list`, `checkout`, `booking_step_1`, `booking_step_2`, `submit_booking`, `cancel_booking`, `format_time_24_hour`, `format_time_12_hour` | ~900 |
   | `payment_views.py` | `create_payment_intent`, `attach_payment_method`, `payment_success` | ~350 |
   | `extension_views.py` | `extension_modal`, `user_booking_extensions`, `check_extension_feasibility`, `request_extension`, `create_extension_payment_intent`, `finalize_extension`, `extension_payment_success` | ~450 |
   | `webhook_views.py` | `paymongo_webhook`, `_handle_payment_paid`, `_handle_payment_failed` | ~200 |
   | `api_views.py` | `get_occupied_dates`, `get_extension_limit`, `user_booking_detail_modal`, `user_declined_booking_modal`, `view_booking_receipt`, `locate_return` | ~450 |

4. Delete old `bookings/views.py` (replaced by `bookings/views/__init__.py`)
5. `urls.py` continues to import `from .views import ...` — **no change needed**

#### Output Verification

- `python manage.py test bookings` — all existing tests pass
- `python manage.py check` — no system check errors
- `python manage.py runserver` — all pages load correctly
- All URL routes resolve identically

---

### Phase 6: Wire Services into Views (DRY Refactor)

**Goal**: Replace inline business logic in views with service calls. This is the only phase that modifies view *behavior* (replacing duplicated code with service calls).

**Estimated size**: ~400 lines of changes across 5 view files

#### Steps

1. In `booking_views.py`:
   - Replace inline notification blocks with `NotificationService.notify_admins_*()`
   - Replace inline advance booking logic in `submit_booking()` with `BookingService.create_advance_booking_from_view()`

2. In `payment_views.py`:
   - Replace inline driver fee context building with `get_driver_fee_context(booking)`
   - Replace inline notification in `payment_success()` with service call

3. In `extension_views.py`:
   - Import `check_extension_feasibility` from service instead of defining locally
   - Import `finalize_extension` from service instead of defining locally
   - Replace inline driver fee calc with `get_driver_fee_context()`

4. In `webhook_views.py`:
   - Import handlers from `payment_service` instead of defining locally

5. In `api_views.py`:
   - Replace inline driver fee calc in `view_booking_receipt()` with service call

#### Output Verification

- `python manage.py test bookings` — all existing tests pass
- Manual testing: Complete a full booking flow end-to-end
- Manual testing: Verify payment success page shows correct driver fee breakdown
- Manual testing: Verify booking cancellation works and notifications are sent

---

## Phase Summary

| Phase | What Changes | New Files | Lines Changed | Risk |
|-------|-------------|-----------|---------------|------|
| 1 | Split `helpers.py` → `helpers/` package | 6 | ~600 | 🟢 Low |
| 2 | Create notification + pricing DRY helpers | 2 | ~250 | 🟢 Low |
| 3 | Extract extension + payment services | 2 | ~400 | 🟡 Medium |
| 4 | Extract booking service | 1 | ~350 | 🟡 Medium |
| 5 | Split `views.py` → `views/` package | 6 | ~2,500 (move) | 🟡 Medium |
| 6 | Wire services into views (DRY) | 0 | ~400 (edits) | 🟠 Higher |

> [!CAUTION]
> **Phase 6 is the only phase that changes runtime behavior.** Phases 1-5 are pure structural moves that don't alter any code paths. Phase 6 should be executed with extra care and verified thoroughly.

---

## Verification Plan

### Automated Tests

After **every phase**:

```bash
python manage.py test bookings -v 2
python manage.py check --deploy
```

### Manual Verification (After Phase 5 & 6)
>
> [!NOTE]
> Manual testing should be performed by the developer after Phase 5 and Phase 6 to ensure the full user flow is intact.

1. **Booking Flow**: Log in → Select car → Step 1 (dates/location) → Step 2 (personal info) → Summary → Submit
2. **Booking List**: Navigate to My Bookings → Verify tabs (Recent/History/Advance) load
3. **Payment Flow**: Create a test booking → Checkout → Verify PayMongo intent creation
4. **Cancellation**: Cancel a pending booking → Verify instance is freed
5. **Receipt**: View a completed booking's receipt → Verify driver fee breakdown
6. **Admin Panel**: Check admin bookings page loads with all columns

---

*Council adjourned. PRD approved by consensus.*
