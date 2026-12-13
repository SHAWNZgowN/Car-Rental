import logging

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from apps.rentals.models import Car
from apps.users.models import Profile
from config.utils.messages import add_message

from ..forms.intake import (
    BookingDetailsForm,
    BookingDocumentUploadForm,
    BookingPersonalInfoForm,
)
from ..services.booking_intake import (
    BookingIntakeError,
    build_step_one_context,
    build_step_one_state,
    build_step_two_context,
    build_step_two_state,
    build_submission,
    build_summary_context,
    clear_intake_session,
    create_booking_from_submission,
    evaluate_step_one_submission,
    get_selected_car_id,
    store_booking_details_session,
    store_personal_info_session,
    store_verified_personal_info_session,
)
from ..services.intake_submission import lock_and_verify_customer_eligibility

logger = logging.getLogger(__name__)


@login_required
def booking(request):
    car_id = get_selected_car_id(request)
    if not car_id:
        add_message(
            request,
            "Please select a car first before proceeding to booking.",
            level="warning",
        )
        return redirect("home")

    car = get_object_or_404(Car, id=car_id)
    return render(
        request, "bookings/bookings.html", build_step_one_context(request, car)
    )


@login_required
def booking_step_1(request, car_id):
    car = get_object_or_404(Car, id=car_id)

    if request.method != "POST":
        return render(
            request,
            "bookings/partials/booking_step_1.html",
            build_step_one_context(request, car),
        )

    try:
        with transaction.atomic():
            lock_and_verify_customer_eligibility(request.user)
    except BookingIntakeError as exc:
        add_message(request, exc.message, level=exc.level)
        return redirect(exc.redirect_name)

    form = BookingDetailsForm(request.POST)
    if not form.is_valid():
        for _, errors in form.errors.items():
            for error in errors:
                add_message(request, error, level="error")
        context = build_step_one_context(
            request,
            car,
            step_state=build_step_one_state(request.POST),
        )
        return render(request, "bookings/partials/booking_step_1.html", context)

    try:
        with transaction.atomic():
            lock_and_verify_customer_eligibility(
                request.user,
                pickup_date=form.cleaned_data["pickup_date"],
                return_date=form.cleaned_data["return_date"],
            )
    except BookingIntakeError as exc:
        add_message(request, exc.message, level=exc.level)
        return redirect(exc.redirect_name)

    evaluation = evaluate_step_one_submission(request.user, car, form.cleaned_data)
    for level, message in evaluation.messages:
        add_message(request, message, level=level)

    if not evaluation.is_valid:
        context = build_step_one_context(
            request,
            car,
            step_state=build_step_one_state(request.POST),
            evaluation=evaluation,
        )
        return render(request, "bookings/partials/booking_step_1.html", context)

    store_booking_details_session(
        request,
        form.cleaned_data,
        is_advance_booking=evaluation.is_advance_booking,
    )

    if request.user.profile.status == Profile.Status.VERIFIED:
        store_verified_personal_info_session(request)
        return render(
            request,
            "bookings/partials/booking_summary.html",
            build_summary_context(request, car, is_verified=True),
        )

    return render(
        request,
        "bookings/partials/booking_step_2.html",
        build_step_two_context(request, car),
    )


@login_required
def booking_step_2(request):
    car_id = get_selected_car_id(request)
    if not car_id:
        add_message(
            request,
            "Your booking session expired. Please select a car again.",
            level="error",
        )
        return redirect("home")

    car = get_object_or_404(Car, id=car_id)
    if request.method != "POST":
        return render(
            request,
            "bookings/partials/booking_step_2.html",
            build_step_two_context(request, car),
        )

    details = request.session.get("booking_details", {})
    try:
        with transaction.atomic():
            lock_and_verify_customer_eligibility(
                request.user,
                pickup_date=parse_date(details.get("pickup_date", "") or ""),
                return_date=parse_date(details.get("return_date", "") or ""),
            )
    except BookingIntakeError as exc:
        add_message(request, exc.message, level=exc.level)
        return redirect(exc.redirect_name)

    form = BookingPersonalInfoForm(request.POST)
    if not form.is_valid():
        add_message(request, "Please correct the errors below.", level="error")
        field_errors = {
            field: errors[0]
            for field, errors in form.errors.items()
            if field != "__all__" and errors
        }
        context = build_step_two_context(
            request,
            car,
            step_state=build_step_two_state(request.POST),
            field_errors=field_errors,
        )
        return render(request, "bookings/partials/booking_step_2.html", context)

    store_personal_info_session(request, form.cleaned_data)
    return render(
        request,
        "bookings/partials/booking_summary.html",
        build_summary_context(request, car, is_verified=False),
    )


@login_required
@require_POST
def submit_booking(request, car_id):
    car = get_object_or_404(Car, id=car_id)

    try:
        submission = build_submission(request, car)
    except BookingIntakeError as exc:
        add_message(request, exc.message, level=exc.level)
        return redirect(exc.redirect_name)

    document_form = BookingDocumentUploadForm(
        request.POST,
        request.FILES,
        profile=request.user.profile,
        with_driver=submission.with_driver,
    )
    if not document_form.is_valid():
        first_error = next(
            (err for errs in document_form.errors.values() for err in errs),
            "Please upload valid image files for all required documents.",
        )
        add_message(request, first_error, level="error")
        return redirect("booking_list")

    try:
        create_booking_from_submission(request, car, submission)
    except BookingIntakeError as exc:
        logger.error("Booking intake submission failed: %s", exc.message, exc_info=True)
        add_message(request, exc.message, level=exc.level)
        return redirect(exc.redirect_name)

    clear_intake_session(request, clear_selected_car=True)
    add_message(
        request,
        "Booking submitted successfully! Awaiting confirmation or payment.",
        level="success",
    )

    return redirect("booking_list")
