# Django Monolith Practice Review

## Scope

This review compares your project against mature Django monoliths that deal with similar pressures:

- reservations and booking windows
- inventory allocation
- payment workflows
- customer-facing pages plus back-office operations

The comparison baseline is:

- [pretix](https://github.com/pretix/pretix) - a mature Django booking/payment/admin monolith for ticket sales
- [django-oscar](https://github.com/django-oscar/django-oscar) - a domain-driven Django commerce monolith with dashboard, stock, checkout, and order flows
- [django-SHOP](https://github.com/awesto/django-shop) - a modular Django monolith with explicit workflow and pricing/modifier concepts

These are not car-rental clones, but they face the same architectural forces your app faces: booking state transitions, constrained inventory, payment orchestration, and staff-facing operations.

## Local Validation Performed

- `venv\Scripts\python.exe manage.py check`
- `venv\Scripts\python.exe manage.py test`

Result:

- Django system checks passed
- `48` tests passed

That means the project is not "broken" in a broad sense. The findings below are mostly about architecture, maintainability, security posture, and long-term monolith discipline.

## Good Practices Already Present

- The repo is already split into domain apps: `bookings`, `rentals`, `users`, `admin_panel`.
- `rentals/models.py` has custom queryset/manager methods instead of pushing every query into views.
- `bookings/services/paymongo_service.py` and `bookings/services/advance_booking_service.py` show the right architectural direction: explicit service objects for external integrations and workflow-heavy logic.
- `admin_panel/views/` has already been split into multiple modules instead of keeping everything in one file.
- There is real automated coverage for core booking and admin flows.

## Findings

### 1. `bookings/views.py` violates the thin-views / high-cohesion practice

- Files:
  - `bookings/views.py`
- Violated practice:
  - Keep Django views thin and let services or domain modules own workflow logic.
  - Avoid "god modules" that mix UI rendering, validation, persistence, payments, webhooks, and domain state transitions.
- Local evidence:
  - The file is `2276` lines long.
  - It has duplicate imports at the top: `django.shortcuts` on lines `3` and `10`, `login_required` on lines `4` and `11`, and `reverse` on lines `23` and `27`.
  - One module handles booking screens, session flow, validation, payment initiation, payment success, webhooks, extension flow, and availability APIs:
    - `booking_step_1` at line `176`
    - `submit_booking` at line `634`
    - `create_payment_intent` at line `1005`
    - `paymongo_webhook` at line `1960`
    - `get_occupied_dates` at line `2123`
    - `get_extension_limit` at line `2304`
  - Pricing logic is repeated instead of fully centralized:
    - `checkout` block around lines `148-170`
    - `payment_success` block around lines `1259-1274`
    - `view_booking_receipt` block around lines `1450-1465`
    - extension pricing around lines `1699-1755`
- Comparison baseline:
  - `django-SHOP` explicitly promotes modular workflows and keeps business behavior programmable instead of burying it in one huge view module.
  - `django-oscar` presents itself as "domain-driven e-commerce for Django" and organizes code under `src/oscar` with a dedicated `tests/` suite rather than one giant request handler module.
  - `pretix` is a large booking monolith, but it is structured as a package-oriented codebase under `src/`, not as a single controller file for most business flows.
- Why this matters:
  - Every booking change risks payment code, extension code, and availability code.
  - It becomes harder to test isolated behavior.
  - New contributors have to understand too much at once.

### 2. `bookings/models.py` hides major workflow and pricing logic inside model methods

- Files:
  - `bookings/models.py`
- Violated practice:
  - Keep model methods focused on model invariants and lightweight behavior.
  - Avoid putting large workflow branches, pricing calculations, and availability policy in `save()`.
- Local evidence:
  - `Booking.save()` starts at line `157` and performs:
    - partial-update branching
    - pricing calculation
    - driver availability checks
    - weekday/weekend rate calculation
    - convenience fee calculation
  - `get_extension_info()` at line `340` duplicates logic that also exists in `bookings/views.py:get_extension_limit` at line `2304`.
  - The model now owns multiple responsibilities:
    - booking pricing
    - driver capacity validation
    - extension eligibility
    - status-derived timestamps
    - walk-in customer display behavior
- Comparison baseline:
  - `django-SHOP` explicitly models pricing/workflow as programmable modifiers and workflows, which makes business rules easier to test and evolve.
  - `django-oscar` is designed around domain components rather than burying order/price workflows in a single model save hook.
- Why this matters:
  - `save()` becomes a surprise side-effect boundary.
  - Partial updates become fragile because callers must know which flags avoid expensive behavior.
  - Duplication between model logic and view logic creates drift.

### 3. `users/models.py` leaks booking policy into the user/profile app

- Files:
  - `users/models.py`
- Violated practice:
  - Keep app boundaries clear in a monolith.
  - Identity/profile models should not become the policy owner for booking eligibility.
- Local evidence:
  - `Profile.has_completed_booking()` imports `Booking`.
  - `Profile.has_active_rental()` imports `Booking`.
  - `Profile.can_book()` contains cross-domain booking policy, active-rental logic, repeat-customer restrictions, and advance-booking exceptions.
- Comparison baseline:
  - `django-oscar` uses domain-driven boundaries so catalog/order/customer responsibilities do not collapse into one model.
  - `pretix` keeps identity, event, and order behavior separated across the monolith instead of pushing order policy into the user profile model.
- Why this matters:
  - Booking rules are now split between `users`, `bookings`, and `rentals`.
  - A profile change can accidentally alter booking behavior.
  - Reusing booking policy elsewhere becomes harder.

### 4. `bookings/helpers.py` is a dumping-ground module and contains dead code

- Files:
  - `bookings/helpers.py`
- Violated practice:
  - Avoid generic `helpers.py` buckets that mix unrelated business concerns.
  - Do not leave unreachable code in production modules.
- Local evidence:
  - This one file mixes:
    - car-instance assignment
    - driver-capacity calculation
    - booking pricing
    - cancellation side effects
    - receipt generation
    - form validation helpers
  - `calculate_booking_costs()` returns a dictionary at line `276`, but lines `287-290` still contain unreachable code after that `return`.
  - The repo already has `bookings/services/advance_booking_service.py` and `bookings/services/paymongo_service.py`, which means the codebase is halfway between "service layer" and "helper bucket".
- Comparison baseline:
  - `pretix`, `django-oscar`, and `django-SHOP` all favor explicit modules/packages over a single catch-all helper file for core domain behavior.
- Why this matters:
  - Dead code signals that the module is hard to review safely.
  - Future contributors will keep adding unrelated logic there because it already became the default bucket.

### 5. `PickupLocation.__str__` is accidentally nested inside `save()`

- Files:
  - `bookings/models.py`
- Violated practice:
  - Basic model correctness and review discipline.
- Local evidence:
  - `PickupLocation.save()` starts around line `548`.
  - `def __str__(self):` is indented inside `save()` around line `554`, so it is not a real model method.
- Comparison baseline:
  - Mature monoliths like `django-oscar` and `pretix` rely heavily on clear model definitions because admin/debug output is part of daily operational work.
- Why this matters:
  - Django will fall back to the default object representation.
  - This is the kind of defect that usually gets caught when model code stays small and model coverage is broader.

### 6. `admin_panel/views/bookings.py` repeats filter/query behavior instead of composing it

- Files:
  - `admin_panel/views/bookings.py`
- Violated practice:
  - Prefer composable query helpers, filters, or small per-tab handlers over one large branch ladder.
  - DRY applies strongly in dashboard code because staff pages change often.
- Local evidence:
  - `booking_list_partial()` starts at line `34` and then branches through:
    - `bookings`
    - `pickups`
    - `returns`
    - `completed`
    - `penalty`
    - `advance`
    - `accounts`
  - Repeated blocks set `available_filters`, parse request params, apply similar `profile_status`, `service_type`, and `search` filters, and build `selected_filters`.
  - The branch ladder runs roughly from lines `40-428`.
- Comparison baseline:
  - Mature admin-heavy monoliths like `pretix` and `django-oscar` separate dashboard concerns into smaller components rather than letting one function own all reporting/filter modes.
- Why this matters:
  - A new filter must be added in several places.
  - Behavior across tabs can drift subtly.
  - Reviewers have to diff hundreds of nearly identical lines.

### 7. `config/settings.py`, `config/settings_test.py`, and `config/urls.py` violate 12-factor configuration and secure defaults

- Files:
  - `config/settings.py`
  - `config/settings_test.py`
  - `config/urls.py`
- Violated practice:
  - Keep configuration environment-driven, portable, and secure by default.
  - Do not check machine-specific paths or local credentials into tracked settings files.
- Local evidence:
  - `ALLOWED_HOSTS` defaults to `"*"` at line `42`.
  - `NPM_BIN_PATH` is hardcoded to a Windows roaming profile path at line `91`.
  - The default database URL includes local credentials at line `154`.
  - `SOCIALACCOUNT_LOGIN_ON_GET = True` and `ACCOUNT_LOGOUT_ON_GET = True` are enabled at lines `238-239`, which weakens safe HTTP semantics for state-changing actions.
  - `config/settings_test.py` hardcodes:
    - DB name
    - username
    - password
    - host
    - port
  - `config/settings_test.py` also prints at import time.
  - `config/urls.py` always appends `static(settings.MEDIA_URL, ...)`, instead of clearly restricting that behavior to development-only URL serving.
- Comparison baseline:
  - `pretix`, `django-oscar`, and `django-SHOP` are maintained as deployable monoliths with explicit security/deployment posture and portable repo structures.
  - None of them use a tracked per-developer Windows `npm.cmd` path as a core settings dependency.
- Why this matters:
  - New environments become brittle.
  - Credentials and host assumptions leak into source control.
  - Production safety depends on developers remembering to override insecure defaults.

### 8. `templates/base.html` and admin/customer templates own too much JavaScript and CSS

- Files:
  - `templates/base.html`
  - `admin_panel/templates/admin_panel/adminBookings.html`
  - `bookings/templates/bookings/booking-list.html`
- Violated practice:
  - Keep templates focused on structure and rendering.
  - Move non-trivial JS/CSS into static assets with clear ownership.
- Local evidence:
  - `templates/base.html` is `433` lines and contains:
    - inline global toast system
    - inline confirmation modal loader
    - `window.csrfToken`
    - page transition script
    - inline styles
  - `adminBookings.html` is `313` lines with:
    - Alpine state bootstrapping from URL params
    - multiple inline `<script>` blocks
    - inline `<style>`
    - DOM-query-heavy behavior for highlighting, filter toggles, and modal loading
  - `booking-list.html` also starts with inline `<style>` and Alpine/HTMX behavior.
- Comparison baseline:
  - Benchmark monoliths keep templates thinner and use static asset pipelines instead of embedding page logic everywhere.
  - `django-SHOP` explicitly argues for composition instead of hard-coded page behavior.
- Why this matters:
  - Frontend behavior is harder to test and reuse.
  - Small UI changes require editing HTML, CSS, and JS in the same template file.
  - Global behavior becomes tightly coupled to exact DOM structure.

### 9. The project hard-codes `django.contrib.auth.models.User` instead of the swappable user model

- Files:
  - `bookings/models.py`
  - `users/models.py`
  - `admin_panel/models.py`
  - `bookings/views.py`
- Violated practice:
  - Use Django's swappable user model interfaces for long-lived projects.
- Local evidence:
  - `bookings/models.py` imports `User` on line `2` and uses it for foreign keys.
  - `users/models.py` imports `User` on line `2` and uses `OneToOneField(User, ...)`.
  - `admin_panel/models.py` imports `User` on line `2`.
  - `bookings/views.py` imports `User` on line `25`.
- Comparison baseline:
  - Reputable Django monoliths are designed around extensibility; deep coupling to `auth.User` makes future customization expensive.
- Why this matters:
  - Replacing or extending authentication later becomes painful.
  - Every app now depends on the concrete auth implementation.

### 10. Internal URLs are hard-coded instead of consistently reversed

- Files:
  - `bookings/helpers.py`
  - `bookings/views.py`
  - `templates/base.html`
- Violated practice:
  - Use named URLs and `reverse()` consistently so route changes are safe.
- Local evidence:
  - Hard-coded admin URLs appear in:
    - `bookings/helpers.py` line `337`
    - `bookings/views.py` lines `902`, `972`, `1237`, `1887`
  - `templates/base.html` builds the confirmation modal URL with a literal `'/admin_panel/confirmation-modal/'`.
- Comparison baseline:
  - Large Django monoliths depend on stable route indirection because URLs change more often than business concepts.
- Why this matters:
  - Route refactors become grep-and-hope work.
  - Hard-coded strings bypass Django's routing abstractions.

### 11. Test coverage is too shallow for the most dangerous workflows

- Files:
  - `bookings/views.py`
  - `bookings/services/advance_booking_service.py`
  - payment/extension/availability endpoints across the booking flow
- Violated practice:
  - Match test depth to business risk, not just to CRUD surface area.
- Local evidence:
  - The suite passes `48` tests, but a search across `*tests.py` found no direct coverage for:
    - `paymongo_webhook`
    - `create_payment_intent`
    - `attach_payment_method`
    - `payment_success`
    - `get_occupied_dates`
    - `get_extension_limit`
    - `request_extension`
    - `finalize_extension`
    - `AdvanceBookingService`
    - `booking_step_1`
    - `submit_booking`
- Comparison baseline:
  - `django-oscar` and `django-SHOP` both expose a visible first-class testing posture with dedicated `tests/`, `pytest.ini`/`tox.ini`, and broader framework-level discipline.
  - Mature booking/payment monoliths like `pretix` lean heavily on automated validation because state transitions and money flows are too risky to leave lightly covered.
- Why this matters:
  - The flows with the highest business and financial risk are the least protected.
  - Regressions can pass the current suite while still breaking checkout, webhooks, or extension availability.

### 12. The repo contains a tracked backup controller file instead of relying on version control

- Files:
  - `admin_panel/views_backup.py`
- Violated practice:
  - Keep one source of truth in the working tree.
  - Use git history and branches for backups, not production-adjacent duplicate modules.
- Local evidence:
  - `admin_panel/views_backup.py` is still present and is `2479` lines long.
  - A repo search found no references to `views_backup`, which means it is effectively dead baggage in the app directory.
  - The file also contains its own `in_staff_group` implementation, which increases duplication risk.
- Comparison baseline:
  - Mature monoliths do not keep "backup" versions of large controller files inside the source tree.
- Why this matters:
  - New contributors cannot immediately tell which file is authoritative.
  - Dead backups encourage copy-paste maintenance instead of real refactoring.

## Benchmark Notes

### Why these repositories are valid comparisons

- `pretix` is a respected Django monolith for bookings, inventory-like constraints, payments, and back-office workflows. Its repo structure and operational maturity make it a strong benchmark for long-lived monolith discipline.
- `django-oscar` explicitly frames itself as a domain-driven Django monolith and keeps a strong separation between app responsibilities, extension points, and tests.
- `django-SHOP` is especially relevant for workflow-heavy pricing and checkout logic because it emphasizes modular views, programmable workflows, and pricing modifiers instead of implicit business logic in model saves and giant views.

## Priority Order If You Refactor This

1. Split `bookings/views.py` by workflow and move pricing/availability/payment rules behind explicit services.
2. Pull pricing, extension, and booking-policy logic out of model `save()` and cross-app models.
3. Fix configuration hygiene in `config/settings.py`, `config/settings_test.py`, and `config/urls.py`.
4. Add tests for payment, webhook, extension, and availability endpoints before changing more booking logic.
5. Remove `admin_panel/views_backup.py` and continue the modularization already started under `admin_panel/views/`.

## Bottom Line

Your project is functional and already shows some mature instincts, but it currently violates several good Django monolith practices around boundary discipline, configuration hygiene, test depth, and separation of concerns.

The biggest issue is not that the code is "bad"; it is that too much important behavior is concentrated in too few places:

- one giant booking view module
- one heavy booking model
- one generic helper bucket
- several templates that double as JavaScript containers

That combination makes a monolith feel fast at first and expensive later. The benchmark repos above show the direction that scales better: explicit domain modules, thinner views, portable settings, and test coverage focused on money and workflow transitions.
