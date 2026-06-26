# Booking Intake First Slice Plan

## Summary

This document is the handoff spec for the first major refactor slice: the booking intake flow from `rentals:book_car` through `bookings:submit_booking`, including the occupied-dates frontend behavior.

This slice is the best first target because it concentrates the largest mix of backend and frontend complexity in one user-critical path. Today, the flow combines request parsing, session orchestration, business validation, pricing calculations, HTMX partial rendering, upload requirements, and booking creation logic across a god view and template-level scripting. Refactoring this area first improves maintainability and testability without forcing a project-wide rewrite.

The intended impact is meaningful but not drastic across the whole project. The blast radius is medium and localized around booking intake. Payment handoff, webhook processing, admin booking operations, POS, extension workflows, and unrelated reporting pages remain untouched in this slice.

## Why This Slice Goes First

- It is a high-traffic and business-critical user journey.
- It exercises both backend and frontend code paths, which makes it a strong candidate for introducing better end-to-end test coverage.
- It can be isolated while preserving current URLs, session keys, and user-facing wizard behavior.
- It creates a repeatable refactor pattern for later work on checkout, payments, admin flows, and other large modules.

## Scope Boundaries

### In Scope

- `rentals:book_car`
- `bookings:booking_step_1`
- `bookings:booking_step_2`
- `bookings:submit_booking`
- `bookings:get_occupied_dates`
- Booking intake partial templates
- The booking date-picker asset used by the intake flow
- Backend tests and browser tests for the intake flow

### Out of Scope

- Checkout and payment handoff
- PayMongo payment intent creation
- Webhook processing
- Admin booking management pages
- POS workflows
- Booking extension workflows
- Unrelated reports
- Broad template cleanup outside the booking intake flow

## Problem Statement

The booking intake flow is currently the most significant structural problem to solve first because it mixes too many responsibilities in one slice of the application:

- validation of dates, locations, payment mode, driver availability, and booking eligibility
- session reads and writes for the multi-step wizard
- repeated or tightly coupled pricing logic
- branching between verified and unverified user journeys
- upload/document requirements
- HTMX partial rendering decisions
- booking creation and advance-booking branching
- frontend date availability behavior wired through template and JavaScript coupling

This makes the flow harder to reason about, harder to test safely, and riskier to modify. The main goal of this slice is to separate concerns while preserving the current behavior that users already depend on.

## Implementation Design

### Backend Design

The refactor should preserve current public behavior while moving the internals toward clearer responsibilities.

#### Public Interfaces To Preserve

The following route names must remain unchanged:

- `rentals:book_car`
- `bookings:booking_step_1`
- `bookings:booking_step_2`
- `bookings:submit_booking`
- `bookings:get_occupied_dates`

The following session keys must remain unchanged:

- `selected_car`
- `booking_details`
- `personal_info`

Database schema must remain unchanged in this slice.

#### Internal Refactor Shape

Move only the intake-related endpoints into a dedicated intake module. This means the existing booking god module should be reduced by relocating the booking-start, step progression, submit, and occupied-dates endpoints into a module focused only on intake. Payment and other downstream flows should remain where they are for now.

Add dedicated Django forms for:

- step 1 booking details validation
- step 2 personal information validation
- submit-stage document validation, or an equivalent validator object with form-like behavior

Introduce a booking intake service responsible for:

- reading and writing the existing session contract
- building the summary context
- centralizing the pricing path used by this flow
- validating submit prerequisites
- creating either a standard booking or an advance booking inside a transaction

This service should be the main place where intake orchestration lives, while views focus on HTTP concerns such as rendering, redirects, HTMX partial responses, and form error handling.

#### Target Responsibilities After Refactor

- Views:
  - parse requests through forms
  - return templates or partials
  - delegate orchestration to intake services
- Forms:
  - validate and normalize request data
  - expose errors consistently to templates and tests
- Intake service:
  - own wizard-state orchestration
  - build summary data
  - call shared pricing logic
  - create the correct booking records

### Frontend Design

The frontend behavior should remain familiar to users while becoming easier to test and maintain.

#### UX Contract To Preserve

- Keep the current wizard-style intake flow.
- Keep the current HTMX progression between steps.
- Keep the verified-user skip behavior if step 1 is valid.
- Keep the existing occupied-dates user experience.

#### Frontend Cleanup In Scope

- Consolidate the duplicate date-picker script into one canonical asset under the app namespace.
- Reduce inline intake-specific JavaScript where practical, but only inside the intake flow.
- Add stable `data-testid` hooks to the intake templates for browser tests.

These selectors should be added for:

- step 1 date fields
- pickup and return location controls where relevant
- continue buttons for step transitions
- step 2 phone and identity fields
- summary submit button
- document upload inputs

The goal is not to redesign the frontend. The goal is to preserve UX while making the flow less fragile and more testable.

## Testing Plan

Every change in this slice must be covered by both backend and frontend testing so regressions can be caught from both sides.

### Backend Test Plan

Add Django tests covering:

- `book_car` seeds `selected_car` correctly and renders the booking start state
- step 1 rejects invalid data such as bad dates, missing required values, or invalid booking conditions
- step 1 sends verified users directly to summary and unverified users to step 2
- step 2 normalizes and validates personal information, including Philippine phone number handling
- summary generation uses one consistent pricing path for totals and fees
- `submit_booking` standard path creates the expected booking records and clears wizard session data
- `submit_booking` advance-booking path creates the expected pending or approval-oriented records
- `get_occupied_dates` returns the expected blocked dates or ranges for overlapping bookings

### Frontend Test Plan

Use Playwright as the browser-testing strategy.

Add browser tests covering:

- unverified user completes step 1, is blocked by invalid step 2 input, then proceeds after correction
- verified user completes step 1 and lands directly on summary
- self-drive flow requires the correct document uploads before successful submit
- blocked dates returned by the occupied-dates API appear correctly in the date-picker UI

Browser tests should run against Django's live test server so they use isolated test data and do not depend on a manually started development server.

## Blast Radius And Risk

### Affected Areas

- booking intake backend flow
- intake partial templates and selectors
- occupied-dates frontend wiring
- session wizard behavior
- new browser-test infrastructure

### Likely Side-Effect Risks

- verified-user skip logic could regress if branching is moved carelessly
- document upload requirements could become stricter or looser than intended if validation is not mirrored correctly
- advance-booking branching could change behavior if the service split misses existing conditions
- HTMX or Alpine interactions could break if template hooks change without browser-test coverage

### Explicitly Unaffected In This Slice

- payment handoff
- webhook processing
- admin booking operations
- POS
- extension flows
- unrelated pages

## Rollback Strategy

Because this slice preserves URLs, session keys, and database schema, rollback is straightforward. If the refactor causes issues, the intake module, forms, services, template updates, and related tests can be reverted as one bounded slice without needing schema rollback or cross-project recovery steps.

## Public Interfaces And Defaults

- Public URLs remain unchanged.
- Database schema remains unchanged.
- Session contract remains unchanged.
- Browser-test strategy defaults to Playwright.
- The first refactor slice defaults to through-submit behavior, not through payment.

## Test Scenarios To Lock Into The Spec

- Verified user reaches summary directly after valid step 1.
- Unverified user must complete step 2 and is blocked by invalid personal information.
- Self-drive flow requires the expected documents before successful submit.
- Standard booking submit creates the expected booking and clears wizard session data.
- Advance booking submit creates the expected pending or approval-oriented records.
- Occupied dates returned by the API are reflected in the date-picker UI.

## Assumptions

- This Markdown file is a planning artifact and should exist before the refactor starts.
- The correct first major problem to tackle is booking intake, not payments or admin pages.
- This slice is intentionally high-impact but localized, so it should not drastically affect unrelated parts of the project.
- The safest way to limit risk is to preserve routes, session keys, schema, and current user-facing flow while improving internal structure and test coverage.
