# Car-Rental Project — Architecture Audit
**Persona: Systems Architect (Clean Backend) + Ad-Hoc Consultant**
**Scope: DRY violations, Separation of Concerns breaches, files ≥ 200 LOC**

---

## Section 1 — Files Exceeding 200 Lines (Ranked by Size)

| # | File | Lines | Layer Role |
|---|------|-------|------------|
| 1 | `bookings/models.py` | **770** | Domain |
| 2 | `bookings/admin.py` | **730** | Interface (Django Admin) |
| 3 | `bookings/services/booking_intake.py` | **778** | Application |
| 4 | `rentals/models.py` | **560** | Domain |
| 5 | `rentals/admin.py` | **448** | Interface |
| 6 | `bookings/views/payments.py` | **447** | Interface |
| 7 | `bookings/services/paymongo_service.py` | **389** | Infrastructure |
| 8 | `admin_panel/views/bookings.py` | **355** (332 effective) | Interface |
| 9 | `bookings/services/advance_booking_service.py` | **304** | Application |
| 10 | `bookings/views/customer_bookings.py` | **260** | Interface |
| 11 | `admin_panel/views/cars.py` | **221** | Interface |
| 12 | `admin_panel/views/penalties.py` | **213** | Interface |
| 13 | `users/admin.py` | **206** | Interface |
| 14 | `admin_panel/views/booking_actions.py` | **205** | Interface |
| 15 | `admin_panel/admin.py` | **201** | Interface |
| 16 | `config/settings.py` | **201** | Configuration |

---

## Section 2 — Separation of Concerns (SoC) Violations

### 🔴 CRITICAL — `bookings/models.py` (770 lines)

**Violation: The Domain model is doing Application and Infrastructure work.**

The `Booking.save()` method (lines 157–247) contains:
1. **Pricing engine logic** — weekday/weekend driver fee calculation with looping over date ranges. This is a Use Case calculation, not a model invariant.
2. **Driver pool availability query** — calls `Driver.get_available_driver_count()` on every save, coupling the domain Entity to an Infrastructure query.
3. **Custom `skip_driver_validation` flag** — a boolean flag leaked into `save()` to work around extension edge cases. This is a code smell indicating that `save()` has too many callers with different intents.

The `Booking.get_extension_info()` method (lines 340–469) contains:
- **150 lines of complex query orchestration** within the model itself — fetching blocking bookings, regular future bookings, calculating buffer days from `settings`, formatting dates. This is an **Application Use Case**, not a domain property.
- It duplicates the logic from the `get_extension_limit` API endpoint (noted in the docstring itself: *"This method mirrors the logic in get_extension_limit API endpoint"*). **Self-acknowledged duplication.**

**The Dependency Rule is inverted here:** the Domain model (`Booking`) directly imports from `django.conf.settings`, which is Infrastructure. A domain entity must never depend on framework or config details.

---

### 🔴 CRITICAL — `bookings/services/booking_intake.py` (778 lines)

**Violation: One service file owns too many responsibilities simultaneously.**

This file is acting as:
1. **Session Manager** — `clear_intake_session`, `seed_selected_car_session`, `store_booking_details_session`, `store_personal_info_session`
2. **View State Builder** — `build_step_one_state`, `build_step_two_state`, `build_step_one_context`, `build_step_two_context`, `build_summary_context`
3. **Business Validator** — `evaluate_step_one_submission` (120-line function)
4. **Orchestrator / Transaction Coordinator** — `create_booking_from_submission`, `build_submission`
5. **Calendar Data Builder** — `build_occupied_dates_payload` (110-line function returning JSON payload for the frontend)

The `build_occupied_dates_payload` function (lines 668–777) is especially concerning: it constructs raw JSON for the UI date-picker. **This is presentation logic living in the application service layer.** The `blocked_ranges` dict with `"type": "own_booking"` is a UI label, not a domain concept.

---

### 🔴 CRITICAL — `bookings/views/payments.py` (447 lines)

**Violation: The view layer contains application orchestration logic that belongs in services.**

The `payment_success` view (lines 171–338) does all of the following inline:
1. Calls PayMongo API via `paymongo.retrieve_payment_intent()`
2. Upserts the `Payment` record
3. Assigns a `car_instance` via `assign_car_instance_to_booking()`
4. Mutates `booking.status` directly
5. Creates admin `Notification` objects in a loop
6. Computes weekday/weekend breakdown for the driver fee display (`current_date` loop, lines 267–275) — **this is the third place this calculation appears** (also in `Booking.save()` and `bookings/services/pricing.py`)

The view's job is to receive HTTP, dispatch to a service, and render. It must not contain transaction coordination, payment confirmation logic, or notification dispatch.

---

### 🔴 CRITICAL — `rentals/models.py` (560 lines)

**Violation: Infrastructure query logic embedded in domain model methods.**

`Driver.get_available_drivers()` and `Driver.get_available_driver_count()` (lines 471–559) contain complex multi-step ORM queries. These are **Selector/Query layer** concerns embedded directly on the model.

`Car.get_available_count_for_dates()` (lines 191–245) performs a 4-step blocking calculation that references `Booking` (a model from a separate app), creating a **cross-app domain dependency**: `rentals.models` imports from `bookings.models` inside a method body to avoid circular imports. This is a symptom of a missing intermediate Query/Selector layer.

---

### 🟠 HIGH — `admin_panel/views/bookings.py` (355 lines)

**Violation: One view function dispatching 7+ tab behaviors with duplicated filter setup.**

`booking_list_partial()` handles `bookings`, `pickups`, `returns`, `completed`, `penalty`, `advance`, and `accounts` tabs via a long `if/elif` chain. Each branch:
- Manually assembles `available_filters` dict (identical structure, 15–20 lines, repeated 6 times)
- Manually extracts the same 4 GET params: `date_range`, `profile_status`, `service_type`, `search`
- Applies the same `apply_common_booking_filters()` call (repeated 6 times)

The `available_filters` dict for `service_type` choices (`with_driver`, `self_drive`) and `profile_status` choices (`Verified`, `Unverified`) is **copy-pasted in every single tab branch**. This is a textbook WET violation.

---

### 🟠 HIGH — `admin_panel/views/__init__.py` (178 lines)

**Violation: `__init__.py` used as a public API re-export hub, but it leaks internal symbols.**

`_payment_status_safe` (a private helper, prefixed with `_`) is exported in `__all__`. Private implementation details are being promoted to the public surface of the `admin_panel.views` package. This directly violates Interface Segregation.

---

### 🟠 HIGH — Duplicate Driver-Fee Weekday/Weekend Calculation (3 locations)

The same date-iteration loop to count weekday vs. weekend days appears in:
1. `bookings/models.py` → `Booking.save()` (lines 220–231)
2. `bookings/views/payments.py` → `payment_success()` (lines 267–275)
3. `bookings/services/pricing.py` → `calculate_booking_costs()` (implied by context)

The canonical implementation is in `pricing.py`, but it is not used by the other two. The `Booking.save()` copy and the view copy are orphaned duplicates of domain knowledge. Any future rate-structure change (e.g., adding a holiday rate) requires three edits to stay consistent.

---

### 🟡 MEDIUM — `bookings/admin.py` (730 lines)

**Observation: Acceptable in nature, but disproportionately large.**

Django Admin classes are Interface layer code and are not expected to be thin. However, at 730 lines, this file contains 4 separate `ModelAdmin` classes. The `status_badge` rendering pattern (colors dict + icon dict + `format_html`) is repeated identically in `BookingAdmin` (lines 220–250) and `BookingExtensionAdmin` (lines 662–676). These could share a single `render_status_badge(status, colors, icons)` helper.

The `decline_info_display` method (lines 263–282) builds HTML by string concatenation inside `format_html()`, bypassing HTML escaping on `obj.decline_reasons` list items. This is a **security concern** (potential XSS if `decline_reasons` data is ever user-supplied and not sanitized at the input boundary).

---

### 🟡 MEDIUM — `bookings/models.py` — `Booking.can_extend()` vs `Booking.get_extension_info()`

Both methods query `Booking.objects.filter(blocks_car_instance=...)` with overlapping criteria. `can_extend()` (lines 295–338) is a simplified boolean check; `get_extension_info()` (lines 340–469) is the full calculation. The boolean check inside `can_extend()` does not call `get_extension_info()` and instead re-implements a subset of the same query logic. There is no single authoritative source for "what blocks an extension."

---

### 🟡 MEDIUM — `config/settings.py` (201 lines) — Flat Configuration

`settings.py` contains hardcoded magic values (`ADVANCE_BOOKING_TURNAROUND_HOURS`, `ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS`, `MAX_EXTENSION_DAYS`, `BOOKING_EXPIRY_SECONDS`) that are used throughout the codebase via scattered `getattr(settings, ..., default)` calls. These `getattr` calls appear in:
- `bookings/models.py`
- `bookings/services/booking_intake.py`
- `bookings/services/advance_booking_service.py`
- `rentals/models.py`
- `admin_panel/views/bookings.py`

There is no single settings accessor/validator module. Each call site re-declares its own default value independently — if two call sites disagree on the default, behavior silently diverges.

---

## Section 3 — DRY Violation Summary

| Duplicated Knowledge | Locations | Risk |
|---|---|---|
| Weekday/weekend day-count loop | `models.py`, `payments.py`, `pricing.py` | Wrong rate calculation on rate change |
| `available_filters` dict construction | 6 branches in `admin_panel/views/bookings.py` | Filter options drift out of sync |
| `status_badge` render pattern | `BookingAdmin`, `BookingExtensionAdmin` | Visual inconsistency on status additions |
| Extension blocking query | `can_extend()`, `get_extension_info()` | Conflicting extension eligibility results |
| `getattr(settings, 'ADVANCE_BOOKING_*', default)` | 5+ files | Silent default mismatch |
| Admin notification creation loop | `booking_intake.py` & `payments.py` → both `create_admin_notifications` | Notification format drift |

---

## Section 4 — Architectural Verdict

### What is clean and correct
- `bookings/services/paymongo_service.py` — the `PayMongoService` class is a well-written Infrastructure Adapter. It has a single clear role, proper error typing, and no domain leakage.
- `bookings/queries/availability.py` — the Query layer concept is right; `find_available_instance` is in the correct place.
- `rentals/models.py` — the `CarQuerySet`/`CarManager` pattern is good; custom querysets are the right abstraction for reusable filtering.

### The structural debt

The core problem is that **the domain layer (`Booking.save()`, `Booking.get_extension_info()`) has absorbed Application Use Case logic**. Under the Dependency Rule, domain entities should express invariants and pure business rules only. They must not query sibling aggregates (other Booking objects) or read `settings`. That logic belongs in the Application layer (services).

Additionally, **the view layer (`payments.py`) has absorbed Application orchestration** that belongs in a dedicated "confirm payment" use case service.

The priority refactoring sequence, grouped by impact:
1. Extract `calculate_driver_fee(booking, pickup_date, return_date)` as the canonical function in `pricing.py` and remove all inline copies
2. Move `Booking.get_extension_info()` out of the model into a dedicated `queries/extensions.py` selector
3. Extract a `PaymentConfirmationService` use case from `views/payments.py`
4. Centralize `settings` access into a single `config/booking_settings.py` accessor
5. Deduplicate the `booking_list_partial` tab branches using a data-driven approach
