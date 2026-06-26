# Booking Intake Architecture Conversation History - March 22, 2026, 10:46 PM +08:00

## Context

This note summarizes the architecture discussion around the first booking-intake refactor. The conversation focused on understanding why the intake flow was split, how the new modules relate to each other, and how to think about future Django app structure decisions without over-refactoring the project.

## Conversation Summary

We first clarified the purpose of `views_intake.py`. Its role is to carve the booking intake wizard out of the very large `bookings/views.py` module and act as the controller layer for the intake flow. It receives HTTP requests, coordinates forms and service calls, and decides what response or template fragment should be returned next.

We then clarified the duplicate-function concern. The old intake-related functions still exist in `bookings/views.py`, but the routed and active intake endpoints now come from `bookings/views_intake.py` through `bookings/urls.py`. In other words, duplicate definitions still exist in the codebase, but only the `views_intake.py` versions are currently active for those routes.

The discussion then moved to `bookings/services/booking_intake.py`. That file exists to hold the workflow and business logic that should not live in the view layer. It centralizes intake-specific session handling, summary preparation, submission orchestration, and availability-related behavior. However, its current size was called out as still too large for an ideal final module. The conclusion was that it is a useful intermediate seam, but not the final modular shape.

We also broke down the roles of the three key files involved in the intake slice:

- `views_intake.py` is the controller or HTTP layer.
- `forms.py` is the request validation and normalization layer.
- `booking_intake.py` is the business and workflow orchestration layer.

The distinction between them was important. The views should coordinate request and response flow. The forms should validate and normalize user-submitted data. The service module should own the booking-intake rules and side-effectful workflow decisions.

The conversation also covered practical file-size guidance. There is no official Django rule that sets a required line count for logic files. Django emphasizes readability rather than rigid module size limits. Python lint tooling such as Pylint does have a default `max-module-lines` threshold of `1000`, but the maintainability target used by many senior teams is much lower. We used practical heuristics rather than claiming a strict standard:

- forms around `50-150` lines are generally healthy
- view/controller modules around `80-200` lines are generally healthy
- service modules around `100-300` lines are generally healthy, with `500+` usually a strong signal to split

We compared that guidance to the current intake-related files:

- `bookings/forms.py` is `112` lines and currently in a healthy range
- `bookings/views_intake.py` is `179` lines and currently acceptable for a cohesive flow-specific module
- `bookings/services/booking_intake.py` is `670` lines and therefore beyond a good final target even if still better than the prior god-view state

From there, the discussion shifted to a broader structural idea: turning large modules such as `views.py` into packages like `views/` with smaller internal modules. The conclusion was that this is a good direction when applied selectively and by responsibility, not as a blanket rule for every Python file in the app. The repository already has a precedent for this pattern in `admin_panel/views/`, which helped validate the idea. However, that package also showed that splitting into folders does not automatically fix cohesion problems if the modules inside remain too large.

The agreed architectural principle was that package-based modularization should be targeted. Files should become packages when they already represent multiple bounded responsibilities. The plan should not be to convert every `*.py` file into a folder just because the pattern exists. In practice, `views/` and `services/` were considered strong candidates for modularization, while `urls.py` and `forms.py` were not urgent problems yet.

We specifically discussed `forms.py` and whether it would eventually grow too large. The answer was yes, it could absolutely grow over time, especially in a bookings app with multiple workflows. But at the moment it is not the problem file in the app. The key point was that `forms.py` usually grows more slowly than `views.py` if the team keeps validation responsibilities disciplined. A future `forms/` package may make sense later, but it is not yet the highest-priority split.

Another major topic was `helpers.py`. We checked whether it was being used in a way that matches reputable Django monoliths. The conclusion was mostly no. Some small reusable functions in that file resemble helper-style or validator-style utilities, but the file as a whole behaves like a dumping-ground module that mixes pricing logic, availability logic, transactional booking logic, receipt generation, cancellation workflows, and field validation. That is not how strong Django monoliths usually structure domain logic. Reputable projects tend to place business logic into purpose-named modules such as processing, pricing, availability, workflow, or service layers rather than a generic `helpers.py`.

That led into a discussion of `validators.py`. We checked the file and found that it is currently empty, so it does not yet have an established responsibility in the app. We then defined what `validators.py` should mean in a Django project: a place for reusable, low-level, field-focused validation rules. The key idea was that validators should usually be pure, reusable, and side-effect free. They validate one value against a rule rather than orchestrating a whole user-submitted form.

We contrasted that with `forms.py`. Forms do indeed validate input, but they work at the whole-form level. They can validate multiple fields together, normalize data, apply conditional rules, and sometimes use surrounding context or database lookups. This was an important distinction because it explained why `validators.py` is not redundant even though forms also perform validation.

The conversation then simplified three important terms that often cause confusion:

- Cross-field checks: validation that depends on more than one field, such as ensuring `return_date` is after `pickup_date`.
- Normalization: cleaning or converting input into one consistent format, such as converting `+639171234567` into `09171234567`.
- Context-aware validation: validation that depends on the situation, such as requiring a driver’s license only when `with_driver` is false.

The final clarification was that validators are best for reusable single-value rules, while forms are best for request-level validation and cross-field logic. Business rules such as car availability, booking eligibility, or transactional booking creation do not belong in validators and only partially belong in forms; they are more appropriate in a service or workflow layer.

## Current Conclusions

- Targeted package-based modularization is a good direction for this app, but blanket folderization is not.
- `bookings/helpers.py` is currently serving as a dumping-ground module rather than a focused helper utility module.
- `bookings/validators.py` should own reusable field-level validation rules when the app is ready to establish that boundary.
- `bookings/forms.py` should own form-level validation, cross-field checks, normalization, and request-aware input cleaning.
- `bookings/services/booking_intake.py` is acceptable as an intermediate refactor seam, but it should be split further later into smaller responsibility-based modules.
- `bookings/views_intake.py` is the active intake controller layer even though older intake-related functions still remain in `bookings/views.py`.
