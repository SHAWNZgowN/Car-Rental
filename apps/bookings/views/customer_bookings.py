import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from config.utils.messages import add_message
from ..models import Booking, BookingExtension, PickupLocation
from ..services.cancellations import check_and_cancel_expired_bookings


logger = logging.getLogger(__name__)


@login_required
def booking_list(request):
    """Display the logged-in user's bookings with tab filtering and pagination."""
    from django.db.models import Count, Q

    check_and_cancel_expired_bookings()
    tab = request.GET.get("tab", "recent")

    base_queryset = Booking.objects.filter(user=request.user).select_related("car").annotate(
        extension_count=Count(
            "extensions",
            filter=Q(extensions__status=BookingExtension.Status.PAID),
        )
    )

    if tab == "history":
        statuses = [Booking.Status.DECLINED, Booking.Status.COMPLETED]
        queryset = base_queryset.filter(status__in=statuses).order_by(
            "-updated_at", "-created_at"
        )
    elif tab == "advance":
        statuses = [Booking.Status.PENDING_CONFIRMATION]
        queryset = base_queryset.filter(status__in=statuses).order_by(
            "pickup_date", "created_at"
        )
    else:
        tab = "recent"
        statuses = [
            Booking.Status.PENDING,
            Booking.Status.APPROVED,
            Booking.Status.PAID,
            Booking.Status.PENALTY,
        ]
        queryset = base_queryset.filter(status__in=statuses).order_by(
            "pickup_date", "created_at"
        )

    paginator = Paginator(queryset, 5)
    page_obj = paginator.get_page(request.GET.get("page"))
    template_name = (
        "bookings/partials/_booking_list_content.html"
        if request.htmx
        else "bookings/booking-list.html"
    )

    return render(
        request,
        template_name,
        {
            "bookings": page_obj,
            "current_tab": tab,
            "BOOKING_EXPIRY_SECONDS": settings.BOOKING_EXPIRY_SECONDS,
        },
    )


@login_required
def checkout(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id)
    context = {
        "booking": booking,
        "PAYMONGO_PUBLIC_KEY": settings.PAYMONGO_PUBLIC_KEY,
    }

    if booking.with_driver:
        weekday_days = 0
        weekend_days = 0
        current_date = booking.pickup_date
        while current_date < booking.return_date:
            if current_date.weekday() < 5:
                weekday_days += 1
            else:
                weekend_days += 1
            current_date += timedelta(days=1)

        context.update(
            {
                "weekday_days": weekday_days,
                "weekend_days": weekend_days,
                "driver_weekday_rate": booking.car.driver_price_per_day,
                "driver_weekend_rate": booking.car.driver_weekend_rate,
            }
        )

    return render(request, "bookings/checkout.html", context)


@login_required
def user_booking_detail_modal(request, booking_id):
    booking = get_object_or_404(
        Booking.objects.select_related(
            "user",
            "car",
            "user__profile",
            "pickup_location",
            "payment",
        ),
        id=booking_id,
        user=request.user,
    )
    return render(
        request,
        "admin_panel/partials/_booking_detail_modal.html",
        {"booking": booking},
    )


@login_required
def user_declined_booking_modal(request, pk):
    booking = get_object_or_404(
        Booking.objects.select_related("user", "car", "declined_by"),
        id=pk,
        user=request.user,
        status=Booking.Status.DECLINED,
    )

    car_available = booking.car.instances.filter(status="available").exists()
    has_active_booking = Booking.objects.filter(
        user=request.user,
        status__in=[Booking.Status.PENDING, Booking.Status.APPROVED, Booking.Status.PAID],
    ).exists()

    disable_reason = ""
    if not car_available:
        disable_reason = "Car is currently unavailable"
    elif has_active_booking:
        disable_reason = "You have an active booking"

    return render(
        request,
        "bookings/partials/_user_declined_booking_modal.html",
        {
            "booking": booking,
            "car_available": car_available,
            "has_active_booking": has_active_booking,
            "button_disabled": not car_available or has_active_booking,
            "disable_reason": disable_reason,
            "decline_reasons": booking.decline_reasons or [],
        },
    )


@login_required
def view_booking_receipt(request, booking_id):
    try:
        booking = get_object_or_404(
            Booking.objects.select_related("payment", "car").prefetch_related("extensions"),
            id=booking_id,
            user=request.user,
        )

        if not hasattr(booking, "payment") or not booking.payment.receipt_number:
            logger.warning(
                "Attempt to view receipt for booking %s without payment/receipt by user %s",
                booking_id,
                request.user.id,
            )
            add_message(
                request,
                "Receipt details are not available for this booking.",
                level="error",
            )
            return redirect("booking_list")

        paid_extensions = booking.extensions.filter(status=BookingExtension.Status.PAID)
        total_extension_cost = sum(ext.total for ext in paid_extensions)
        context = {
            "booking": booking,
            "payment": booking.payment,
            "total_extension_cost": total_extension_cost,
        }

        if booking.with_driver:
            weekday_days = 0
            weekend_days = 0
            current_date = booking.pickup_date
            while current_date < booking.return_date:
                if current_date.weekday() < 5:
                    weekday_days += 1
                else:
                    weekend_days += 1
                current_date += timedelta(days=1)
            context.update(
                {
                    "weekday_days": weekday_days,
                    "weekend_days": weekend_days,
                    "driver_weekday_rate": booking.car.driver_price_per_day,
                    "driver_weekend_rate": booking.car.driver_weekend_rate,
                }
            )

        return render(request, "bookings/partials/payment_success.html", context)
    except Exception:
        logger.exception("Error viewing receipt for booking %s", booking_id)
        add_message(
            request,
            "An unexpected error occurred while trying to view the receipt.",
            level="error",
        )
        return redirect("booking_list")


@login_required
def locate_return(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id, user=request.user)
    office = PickupLocation.get_rental_office()
    if office and office.google_maps_link:
        return redirect(office.google_maps_link)
    add_message(
        request,
        "Rental office location is not configured. Please contact support.",
        level="error",
    )
    return redirect("booking_list")


@login_required
@require_POST
def cancel_booking(request, booking_id):
    """Cancel an eligible booking and free associated resources."""
    from django.contrib.auth.models import User
    from django.db import transaction
    from apps.admin_panel.models import Notification
    from apps.rentals.models import CarInstance, Driver

    try:
        booking = get_object_or_404(Booking, id=booking_id, user=request.user)

        if booking.status not in [
            Booking.Status.PENDING,
            Booking.Status.APPROVED,
            Booking.Status.PENDING_CONFIRMATION,
        ]:
            add_message(
                request,
                f"Booking #{booking.id} cannot be cancelled because its status is '{booking.get_status_display()}'.",
                level="error",
            )
            return redirect("booking_list")

        with transaction.atomic():
            booking.status = Booking.Status.CANCELED
            booking.save(update_fields=["status"])

            if booking.blocks_car_instance:
                booking.blocks_car_instance = None
                booking.save(update_fields=["blocks_car_instance"])
                logger.info("Cleared shadow lock for cancelled advance booking #%s", booking.id)

            admins = User.objects.filter(is_staff=True)
            for admin in admins:
                Notification.objects.create(
                    user=admin,
                    message=f"Booking #{booking.id} was cancelled by {booking.user.username}.",
                    link=f"/admin_panel/adminBookings/?tab=bookings&status=canceled&highlight={booking.id}",
                )

            if booking.car_instance:
                booking.car_instance.status = CarInstance.Status.AVAILABLE
                booking.car_instance.save(update_fields=["status"])
                logger.info(
                    "Freed CarInstance %s from cancelled booking %s",
                    booking.car_instance.plate_number,
                    booking.id,
                )

            if booking.driver:
                try:
                    booking.driver.status = Driver.Status.AVAILABLE
                    booking.driver.save(update_fields=["status"])
                except Exception:
                    logger.exception(
                        "Failed to free driver for cancelled booking %s", booking.id
                    )

        add_message(request, "Booking has been successfully cancelled.", level="success")
    except Exception:
        logger.exception("Error cancelling booking %s", booking_id)
        add_message(
            request,
            "An unexpected error occurred while trying to cancel the booking. Please try again.",
            level="error",
        )

    return redirect("booking_list")
