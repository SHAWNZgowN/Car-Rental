# COUNCIL TRANSCRIPT — Bookings Backend Reorganization

**Date**: 2026-03-03  
**Moderator**: Council Orchestrator  
**Personas Invited**: Systems Architect (Backend)  
**Scope**: `bookings/` Django app — backend logic only

---

## PHASE 1: INITIALIZATION

- **Lessons File**: Empty — no prior council history.
- **Persona**: `/backend` (Systems Architect) loaded.

---

## PHASE 2: THE DEBATE

### 2A — THE PITCH (Systems Architect)

#### Current State Analysis

The `bookings/` module is a **2442-line monolithic `views.py`** that violates nearly every principle of Clean Architecture:

| File | Lines | Role |
|------|-------|------|
| `views.py` | 2,442 | Views + business logic + payment + webhooks + extensions + API endpoints |
| `models.py` | 770 | Domain models (Booking, Payment, PickupLocation, Penalty, BookingExtension, AdvanceBookingRequest) |
| `helpers.py` | 544 | Some extracted helpers (availability, cancellation, receipts, validation) |
| `admin.py` | 730 | Django admin configuration |
| `services/advance_booking_service.py` | 311 | Advance booking service (partially extracted) |
| `services/paymongo_service.py` | 389 | PayMongo API client (well-isolated) |
| `signals.py` | 70 | Auto-verify user on first completed booking |
| `urls.py` | 45 | URL routing |
| `tests.py` | 720 | Unit tests for model and helpers |

#### Architectural Violations Identified

1. **God Object (`views.py`)**: 33+ functions spanning 5 distinct domains (booking flow, payments, extensions, webhooks, API endpoints) all in one file.

2. **Duplicated Business Logic**: Driver fee calculation is copied in at least 4 places:
   - `Booking.save()` (models.py:217-231)
   - `checkout()` (views.py:148-163)
   - `payment_success()` (views.py:1259-1275)
   - `view_booking_receipt()` (views.py:1449-1466)
   - `request_extension()` (views.py:1697-1719)

3. **Mixed Concerns in Views**: `submit_booking()` (lines 633-934, **301 lines**) handles session parsing, validation, profile updates, file uploads, booking creation, advance booking logic, notification creation, and session cleanup — all in one function.

4. **Inline Imports**: 15+ lazy imports scattered throughout views.py (`from bookings.helpers import ...`, `from bookings.services import ...`, `from django.conf import settings`) instead of top-level imports.

5. **Business Logic in Templates**: The driver weekday/weekend breakdown is recalculated identically in `checkout`, `payment_success`, and `view_booking_receipt` for template context.

6. **Non-Service Payment Handling**: Payment intent creation, attachment, confirmation, and webhook handling are raw view functions instead of service methods.

7. **Missing Domain Boundaries**: `check_extension_feasibility()` is a standalone function in views.py (line 1558) — it should be a service or model method.

8. **Notification Creation Scattered**: Admin notifications are created inline in 6+ different view functions with inconsistent formatting.

#### Proposed Architecture (Clean Boundaries)

```
bookings/
├── models.py                    # Domain Entities (UNCHANGED)
├── admin.py                     # Admin config (UNCHANGED)
├── urls.py                      # URL routing (UPDATED imports only)
├── signals.py                   # Django signals (UNCHANGED)
├── apps.py                      # App config (UNCHANGED)
├── validators.py                # (if needed)
├── tests.py                     # Tests (EXPANDED later)
│
├── services/                    # SERVICE LAYER (Use Cases)
│   ├── __init__.py
│   ├── booking_service.py       # Core booking CRUD + validation
│   ├── payment_service.py       # Payment intent lifecycle
│   ├── extension_service.py     # Extension feasibility + finalization
│   ├── advance_booking_service.py  # (EXISTING, minimal changes)
│   ├── paymongo_service.py      # (EXISTING, UNCHANGED)
│   └── notification_service.py  # Centralized notification creation
│
├── helpers/                     # PURE UTILITY FUNCTIONS
│   ├── __init__.py
│   ├── availability.py          # find_available_instance, check_driver_availability
│   ├── pricing.py               # calculate_booking_costs, driver fee breakdown
│   ├── validation.py            # validate_ph_phone, validate_name
│   ├── receipt.py               # generate_receipt_for_booking
│   └── cancellation.py          # cancel_booking_logic, check_and_cancel_expired
│
├── views/                       # THIN CONTROLLERS (Adapters)
│   ├── __init__.py
│   ├── booking_views.py         # booking, booking_list, booking_step_1/2, submit_booking
│   ├── payment_views.py         # create_payment_intent, attach_payment_method, payment_success
│   ├── extension_views.py       # extension_modal, request_extension, extension_payment
│   ├── webhook_views.py         # paymongo_webhook
│   └── api_views.py             # get_occupied_dates, get_extension_limit, receipt modal
│
├── templates/...                # (UNCHANGED)
└── migrations/...               # (UNCHANGED)
```

### 2B — THE INQUISITION (Moderator as QA Proxy)

Since only the Backend persona was invited, the Moderator performs a QA review:

1. **Frontend Impact**: The user explicitly requires NO frontend breakage. All URL names, template names, and view signatures MUST remain identical. The refactoring is purely internal restructuring — the `urls.py` imports change from `from .views import X` to `from .views import X` (same public API via `views/__init__.py`).

2. **Test Coverage**: Existing tests in `tests.py` import from `.models` and `.helpers` — these paths remain stable. Views are tested implicitly through Django's test client, not direct imports.

3. **Token Budget**: Each phase must be executable within Gemini 2.0 Flash's ~32K output token limit (~1000 lines of code per phase). The plan must be decomposed into phases of ≤800 lines of net change.

---

## PHASE 3: SYNTHESIS & CONSENSUS

The Moderator synthesizes the following consensus:

1. **All 33 existing functions are preserved** — zero deletions.
2. **No model changes** — no migrations needed.
3. **No template changes** — no frontend impact.
4. **No URL name changes** — `urls.py` only changes import paths.
5. **Phased execution** — each phase produces a working, testable state.
6. **Service layer extractions** use the exact same function signatures.

---

*End of transcript.*
