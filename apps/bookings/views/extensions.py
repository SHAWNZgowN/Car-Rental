import json
import logging
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from apps.rentals.models import CarInstance

from ..models import Booking, BookingExtension
from ..permissions import can_extend_booking, can_view_booking
from ..services.extensions import check_extension_feasibility
from ..services.paymongo_service import PayMongoError, paymongo

logger = logging.getLogger(__name__)


@login_required
def extension_modal(request, booking_id):
    booking = get_object_or_404(
        Booking.objects.select_related("car", "car_instance"),
        id=booking_id,
        user=request.user,
    )

    can_extend, err_msg = can_extend_booking(request.user, booking)
    if not can_extend:
        return JsonResponse({"error": err_msg}, status=400)

    return render(
        request,
        "bookings/partials/_extension_modal.html",
        {"booking": booking, "PAYMONGO_PUBLIC_KEY": settings.PAYMONGO_PUBLIC_KEY},
    )


@login_required
def user_booking_extensions(request, booking_id):
    booking = get_object_or_404(
        Booking.objects.prefetch_related("extensions"),
        id=booking_id,
        user=request.user,
    )
    extensions = booking.extensions.filter(
        status=BookingExtension.Status.PAID
    ).order_by("created_at")
    return render(
        request,
        "bookings/partials/_extension_history_modal.html",
        {
            "booking": booking,
            "extensions": extensions,
            "total_extension_cost": sum(ext.total for ext in extensions),
            "total_days_added": sum(ext.number_of_days for ext in extensions),
        },
    )


@login_required
@require_POST
def request_extension(request, booking_id):
    try:
        data = json.loads(request.body)
        new_return_str = data.get("new_return_date")
    except (json.JSONDecodeError, AttributeError):
        new_return_str = request.POST.get("new_return_date")

    try:
        new_return_date = parse_date(new_return_str)
        if not new_return_date:
            raise ValueError("Invalid date format")
    except Exception:
        return JsonResponse({"error": "Invalid date format."}, status=400)

    # Lock booking + vehicle so concurrent requests/bookings can't both pass the check
    with transaction.atomic():
        booking = (
            Booking.objects.select_for_update()
            .select_related("car")
            .filter(pk=booking_id, user=request.user)
            .first()
        )
        if booking is None:
            return JsonResponse({"error": "Booking not found."}, status=404)
        if booking.car_instance_id:
            CarInstance.objects.select_for_update().get(pk=booking.car_instance_id)

        allowed, reason = check_extension_feasibility(booking, new_return_date)
        if not allowed:
            return JsonResponse({"error": reason}, status=400)

        BookingExtension.objects.filter(
            booking=booking,
            status=BookingExtension.Status.RESERVED,
        ).update(status=BookingExtension.Status.CANCELLED)

        extension = _create_reserved_extension(booking, new_return_date)

    extension_days = extension.number_of_days
    subtotal, driver_fee, convenience_fee, total = (
        extension.subtotal,
        extension.driver_fee,
        extension.convenience_fee,
        extension.total,
    )
    driver_weekday_days = driver_weekend_days = 0
    driver_weekday_rate = driver_weekend_rate = Decimal("0.00")
    if booking.with_driver:
        for i in range(extension_days):
            if (booking.return_date + timedelta(days=i)).weekday() >= 5:
                driver_weekend_days += 1
            else:
                driver_weekday_days += 1
        driver_weekday_rate = booking.car.driver_price_per_day or Decimal("1500.00")
        driver_weekend_rate = booking.car.driver_weekend_rate or Decimal("2000.00")

    logger.info(
        "Extension #%s reserved for Booking #%s by user %s",
        extension.id,
        booking.pk,
        request.user.username,
    )

    return JsonResponse(
        {
            "success": True,
            "extension_id": extension.id,
            "days": extension_days,
            "subtotal": str(subtotal),
            "driver_fee": str(driver_fee),
            "driver_fee_breakdown": {
                "weekday_days": driver_weekday_days,
                "weekend_days": driver_weekend_days,
                "weekday_rate": str(driver_weekday_rate),
                "weekend_rate": str(driver_weekend_rate),
            }
            if booking.with_driver
            else None,
            "convenience_fee": str(convenience_fee),
            "total": str(total),
            "new_return_date": new_return_date.strftime("%B %d, %Y"),
            "expires_at": extension.reserved_until.isoformat(),
        }
    )


def _create_reserved_extension(booking, new_return_date):
    """Price the extension and persist it as a 15-minute RESERVED hold."""
    extension_days = (new_return_date - booking.return_date).days
    subtotal = (booking.car.price * Decimal(extension_days)).quantize(Decimal("0.01"))

    driver_fee = Decimal("0.00")
    if booking.with_driver:
        weekend_days = sum(
            (booking.return_date + timedelta(days=i)).weekday() >= 5
            for i in range(extension_days)
        )
        weekday_rate = booking.car.driver_price_per_day or Decimal("1500.00")
        weekend_rate = booking.car.driver_weekend_rate or Decimal("2000.00")
        driver_fee = (
            Decimal(extension_days - weekend_days) * weekday_rate
            + Decimal(weekend_days) * weekend_rate
        ).quantize(Decimal("0.01"))

    base_for_fee = subtotal + driver_fee
    convenience_fee = (base_for_fee * Decimal("0.026")).quantize(Decimal("0.01"))
    total = (base_for_fee + convenience_fee).quantize(Decimal("0.01"))

    return BookingExtension.objects.create(
        booking=booking,
        previous_return_date=booking.return_date,
        new_return_date=new_return_date,
        number_of_days=extension_days,
        subtotal=subtotal,
        driver_fee=driver_fee,
        convenience_fee=convenience_fee,
        total=total,
        status=BookingExtension.Status.RESERVED,
        reserved_until=timezone.now() + timedelta(minutes=15),
    )


@login_required
@require_POST
def create_extension_payment_intent(request, extension_id):
    extension = get_object_or_404(
        BookingExtension.objects.select_related("booking__user"),
        pk=extension_id,
    )
    if not can_view_booking(request.user, extension.booking):
        return JsonResponse(
            {"error": "You do not have permission to access this extension."},
            status=403,
        )
    try:
        if extension.is_reservation_expired():
            extension.status = BookingExtension.Status.CANCELLED
            extension.save(update_fields=["status", "updated_at"])
            return JsonResponse(
                {"error": "Reservation expired. Please request extension again."},
                status=400,
            )

        if extension.status != BookingExtension.Status.RESERVED:
            return JsonResponse({"error": "Invalid extension status."}, status=400)

        intent_result = paymongo.create_payment_intent(
            amount=int(extension.total * 100),
            description=f"Booking Extension #{extension.id} - {extension.number_of_days} days",
            payment_methods=["gcash", "paymaya", "card"],
            statement_descriptor="Car Rental Extension",
            metadata={
                "extension_id": str(extension.id),
                "booking_id": str(extension.booking.id),
                "user_id": str(request.user.id),
            },
        )

        extension.payment_intent_id = intent_result["id"]
        extension.save(update_fields=["payment_intent_id", "updated_at"])

        logger.info(
            "Payment intent %s created for Extension #%s",
            intent_result["id"],
            extension.id,
        )
        return JsonResponse(
            {
                "success": True,
                "client_key": intent_result["client_key"],
                "payment_intent_id": intent_result["id"],
            }
        )
    except PayMongoError as exc:
        logger.error("PayMongo extension payment intent error: %s", exc)
        return JsonResponse(
            {"error": f"Payment initialization failed: {exc.message}"},
            status=500,
        )
    except Exception:
        logger.exception("Error creating extension payment intent")
        return JsonResponse({"error": "An error occurred."}, status=500)
