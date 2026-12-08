"""Payment processing views and endpoints for bookings and extensions."""

import json
import logging

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from config.utils.messages import add_message

from ..models import Booking, BookingExtension, Payment
from ..permissions import can_view_booking
from ..serializers import AttachPaymentMethodSerializer
from ..services.payment_events import handle_payment_failed, handle_payment_paid
from ..services.paymongo_service import (
    PayMongoError,
    booking_payment_service,
    paymongo,
)
from ..services.receipts import build_booking_receipt_context
from .webhooks import process_paymongo_webhook

logger = logging.getLogger(__name__)

__all__ = [
    "attach_payment_method",
    "booking_payment_service",
    "create_payment_intent",
    "extension_payment_success",
    "handle_payment_failed",
    "handle_payment_paid",
    "payment_success",
    "paymongo",
    "paymongo_webhook",
]


def _resolve_intent_booking(payment_intent_id):
    ext = (
        BookingExtension.objects.select_related("booking")
        .filter(payment_intent_id=payment_intent_id)
        .first()
    )
    if ext:
        return True, ext.booking
    payment = (
        Payment.objects.select_related("booking")
        .filter(payment_intent_id=payment_intent_id)
        .first()
    )
    return (False, payment.booking) if payment else (False, None)


@login_required
@require_POST
def create_payment_intent(request, booking_id):
    """Create a PayMongo payment intent for a customer booking."""
    booking = get_object_or_404(Booking, pk=booking_id)
    if not can_view_booking(request.user, booking):
        return JsonResponse({"error": "Permission denied."}, status=403)
    try:
        if booking.payment_method != Booking.PaymentMethod.ONLINE_PAYMENT:
            return JsonResponse({"error": "Booking is not for online payment."}, status=400)
        return JsonResponse(
            booking_payment_service.create_booking_payment_intent(booking, request.user)
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except PayMongoError as exc:
        return JsonResponse({"error": f"Payment Gateway Error: {exc.message}"}, status=400)
    except Exception:
        logger.exception("Unexpected Error creating intent for booking %s", booking_id)
        return JsonResponse(
            {"error": "An internal server error occurred while initiating payment."},
            status=500,
        )


@login_required
@require_POST
def attach_payment_method(request):
    """Attach payment method identifier to an existing payment intent."""
    try:
        serializer = AttachPaymentMethodSerializer(
            data=json.loads(request.body.decode("utf-8"))
        )
        if not serializer.is_valid():
            return JsonResponse({"error": "Missing required payment identifiers."}, status=400)
        pi_id = serializer.validated_data["payment_intent_id"]
        pm_id = serializer.validated_data["payment_method_id"]

        is_extension, booking = _resolve_intent_booking(pi_id)
        if not booking:
            return JsonResponse({"error": "Payment intent not found."}, status=404)
        if not can_view_booking(request.user, booking):
            return JsonResponse({"error": "Permission denied."}, status=403)

        return_url = request.build_absolute_uri(
            reverse("extension_payment_success" if is_extension else "payment_confirmation")
        )
        return JsonResponse(
            booking_payment_service.attach_payment_method(
                payment_intent_id=pi_id,
                payment_method_id=pm_id,
                return_url=return_url,
                is_extension=is_extension,
            )
        )
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid request data format."}, status=400)
    except PayMongoError as exc:
        return JsonResponse({"error": f"Payment Gateway Error: {exc.message}"}, status=400)
    except Exception:
        logger.exception("Unexpected Error in attach_payment_method")
        return JsonResponse(
            {"error": "An internal server error occurred while attaching payment method."},
            status=500,
        )


def _render_failed(request, message, status=200, **context):
    return render(
        request,
        "bookings/partials/payment_failed.html",
        {"message": message, **context},
        status=status,
    )


@login_required
def payment_success(request):
    """Confirm and fulfill successful customer payment from redirect callback."""
    payment_intent_id = request.GET.get("payment_intent_id")
    if not payment_intent_id:
        add_message(request, "Payment information missing. Cannot confirm status.", level="error")
        return _render_failed(request, "Missing payment intent ID.", status=400)

    payment_record = (
        Payment.objects.select_related("booking")
        .filter(payment_intent_id=payment_intent_id)
        .first()
    )
    if not payment_record:
        add_message(request, "Payment record not found.", level="error")
        return _render_failed(request, "Payment record not found.", status=404)
    if not can_view_booking(request.user, payment_record.booking):
        return _render_failed(request, "You do not have permission to access this payment.", status=403)

    try:
        success, message, result = booking_payment_service.confirm_booking_payment(
            payment_intent_id
        )
        payment = result.get("payment")
        booking = result.get("booking")

        if success:
            add_message(request, message, level="success")
            context = build_booking_receipt_context(booking)
            context["payment"] = payment
            return render(request, "bookings/partials/payment_success.html", context)

        if result.get("is_pending"):
            add_message(request, message, level="error")
            return _render_failed(
                request,
                "Your payment is currently being processed.",
                title="Payment Processing",
                details=f"The current status is '{result.get('status')}'. This might take a moment. Please wait or check your booking details page later for the final status.",
                payment_intent_id=payment_intent_id,
                is_pending_status=True,
                payment=payment,
                booking=booking,
            )

        add_message(request, message, level="error")
        return _render_failed(request, message, payment=payment, booking=booking)
    except PayMongoError as exc:
        add_message(request, f"Error verifying payment: {exc.message}", level="error")
        return _render_failed(request, f"Error from Payment Gateway: {exc.message}")
    except Exception:
        logger.exception(
            "Unexpected Error in payment_success for PI %s", payment_intent_id
        )
        add_message(
            request,
            "An unexpected error occurred while verifying your payment.",
            level="error",
        )
        return _render_failed(request, "An internal error occurred.")


@login_required
def extension_payment_success(request):
    """Confirm and fulfill successful extension payment from redirect callback."""
    payment_intent_id = request.GET.get("payment_intent_id")
    if not payment_intent_id:
        add_message(request, "Missing payment information.", level="error")
        return redirect("booking_list")

    extension_record = (
        BookingExtension.objects.select_related("booking")
        .filter(payment_intent_id=payment_intent_id)
        .first()
    )
    if not extension_record:
        add_message(request, "Extension record not found.", level="error")
        return redirect("booking_list")
    if not can_view_booking(request.user, extension_record.booking):
        return HttpResponseForbidden("You do not have permission to access this extension payment.")

    try:
        success, message, extension = booking_payment_service.confirm_extension_payment(payment_intent_id)
        add_message(request, message, level="success" if success else "error")
        return redirect("booking_list")
    except BookingExtension.DoesNotExist:
        add_message(request, "Extension record not found.", level="error")
        return redirect("booking_list")
    except PayMongoError as exc:
        add_message(request, f"Payment verification error: {exc.message}. Please contact support.", level="error")
        return redirect("booking_list")
    except Exception:
        logger.exception("Extension payment confirmation error")
        add_message(request, "An error occurred. Please contact support if payment was deducted.", level="error")
        return redirect("booking_list")


@csrf_exempt
@require_POST
def paymongo_webhook(request):
    """Receive and dispatch PayMongo webhook events."""
    return process_paymongo_webhook(
        request,
        verify_fn=booking_payment_service.verify_and_parse_webhook,
        on_paid=handle_payment_paid,
        on_failed=handle_payment_failed,
    )
