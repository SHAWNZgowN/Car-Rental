# Coding Standards

Concise engineering guardrails for `Car-Rental`. Enforced alongside `ruff`, `djlint`, and `config/tests/test_architecture_audit.py`.

## Concurrency & Transactions
- **Canonical lock order:** Acquire `select_for_update()` locks in strict order: `Booking -> Payment -> CarInstance -> Driver`. When locking multiple rows in the same table (e.g., drivers), order by ascending primary key (`order_by("pk")`).
- **Savepoint & `on_commit` safety:** Never catch and swallow database exceptions inside an outer `transaction.atomic()` block without wrapping the fallible DB operation in an inner `transaction.atomic()` savepoint (PostgreSQL aborts the outer transaction on any unhandled DB error). Defer non-critical side effects (notifications, webhooks, external I/O) with `transaction.on_commit(...)` where practical.
- **No external I/O inside locks:** Keep cloud uploads and external HTTP calls outside open database transactions whenever possible.

## Testing
- **Producer-to-consumer tests:** Verify observable behavior (HTTP responses, redirects, headers, persisted DB state, exported cell values) from real producers through real consumers at the highest practical seam rather than hand-crafting DB state that bypasses producers.
- **Real SDK verification:** Test external SDK helpers (e.g., Cloudinary signed URL generation) against the real SDK with test credentials rather than mocking away the signing call.
- **Deterministic dates:** Pin date-sensitive filter/schedule tests to fixed calendar dates so they pass identically on weekdays and weekends.

## UI & Security
- **UI caller checks:** Whenever changing a shared partial, modal, or endpoint contract (such as `confirmation_modal` or HTMX responses), grep and verify every template and JS caller end-to-end.
- **Safe HTML & URLs:** Pass all dynamic values to Django's `format_html()` as positional arguments (never f-strings or 0-arg `format_html(dynamic_str)`). Validate external/user URLs for `http`/`https` schemes before rendering `href`.
- **Private PII storage:** Store identity documents and driver's licenses in `private_documents` storage (`get_private_document_storage`), never public media, and deliver them only through authorized views with `Cache-Control: private, no-store`.
- **Shared utilities:** Place cross-app utilities (sanitizers, availability, messages, rate limiting) in `config/utils/` to avoid reversed app dependencies (e.g., `bookings` importing from `admin_panel`).

## Architecture Ceiling
- Keep every Python module under `apps/*/models`, `apps/*/views`, `apps/*/services`, and `apps/*/admin` at **<= 300 lines** (enforced by `LineCountAuditTests`).
