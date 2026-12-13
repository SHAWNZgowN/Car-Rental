# Project Context (`Car-Rental`)

Single-source-of-truth navigation map and verification commands for the Car-Rental Django monolith.

## Architecture & Navigation
- `apps/users/` — Accounts, `Profile` verification, customer notifications, private identity document storage (`storage.py`) and delivery (`views.py`).
- `apps/rentals/` — Vehicle catalog (`Car`), physical fleet units (`CarInstance`), and `Driver` pool + private driver license delivery (`views.py`).
- `apps/bookings/` — Customer booking intake, pricing (`services/pricing.py`), cancellation, PayMongo payments & webhooks, extensions, and `Booking` / `Payment` / `BookingExtension` / `Penalty` models.
- `apps/admin_panel/` — Staff operations: booking management, POS walk-in cashier, fleet management, penalties, rental start/complete, calendar, reports, and Excel exports.
- `config/settings/` — Split settings (`base.py`, `development.py`, `production.py`, `test.py`).
- `config/utils/` — Shared cross-app utilities (`availability.py`, `messages.py`, `rate_limit.py`, `sanitizers.py`).
- `templates/` — Shared base layout (`base.html`), navigation, and HTMX confirmation modal (`partials/_confirmation_modal.html`).
- `CODING_STANDARDS.md` — Lock ordering, transaction/savepoint rules, testing standards, and security/line-count guardrails.

## Domain Glossary
- **Car vs. CarInstance:** `Car` is a vehicle model/listing; `CarInstance` is a physical vehicle with a unique `plate_number` and lifecycle status (`available`, `booked`, `in_use`, `maintenance`).
- **Booking statuses:** `pending` -> `approved` -> `paid` -> `completed` (or `penalty`, `canceled`, `declined`, `pending_confirmation` for advance bookings).
- **Advance booking / shadow lock:** A `pending_confirmation` booking queued behind an active rental, linked via `blocks_car_instance` and `conflicting_with_active_booking`.
- **Walk-in booking:** Staff-created POS booking with `user=None` and `guest_*` fields.
- **Private documents:** Customer government IDs/licenses and staff `Driver` licenses stored in `STORAGES["private_documents"]`, delivered only via authenticated views.

## Verification Commands
```bash
# Python lint
ruff check .

# Django template lint
djlint --lint templates apps

# Migration sync check
python manage.py makemigrations --check --dry-run --settings=config.settings.test

# Full test suite
python manage.py test --settings=config.settings.test
```
