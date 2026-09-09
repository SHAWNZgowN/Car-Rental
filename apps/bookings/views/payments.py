"""Payment processing views and endpoints for bookings and extensions."""

import json
import logging

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from config.utils.messages import add_message

from ..models import Booking, BookingExtension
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


@login_required
@csrf_exempt
@require_POST
def create_payment_intent(request, booking_id):
    """Create a PayMongo payment intent for a customer booking."""
    booking = get_object_or_404(Booking, pk=booking_id, user=request.user)
    try:
        if booking.payment_method != Booking.PaymentMethod.ONLINE_PAYMENT:
            return JsonResponse(
                {"error": "Booking is not for online payment."}, status=400
            )
        return JsonResponse(
            booking_payment_service.create_booking_payment_intent(booking, request.user)
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except PayMongoError as exc:
        return JsonResponse(
            {"error": f"Payment Gateway Error: {exc.message}"}, status=400
        )
    except Exception:
        logger.exception("Unexpected Error creating intent for booking %s", booking_id)
        return JsonResponse(
            {"error": "An internal server error occurred while initiating payment."},
            status=500,
        )


@csrf_exempt
@require_POST
def attach_payment_method(request):
    """Attach payment method identifier to an existing payment intent."""
    try:
        data = json.loads(request.body.decode("utf-8"))
        serializer = AttachPaymentMethodSerializer(data=data)
        if not serializer.is_valid():
            return JsonResponse(
                {"error": "Missing required payment identifiers."}, status=400
            )
        payment_intent_id = serializer.validated_data["payment_intent_id"]
        payment_method_id = serializer.validated_data["payment_method_id"]

        is_extension = BookingExtension.objects.filter(
            payment_intent_id=payment_intent_id
        ).exists()
        return_url = request.build_absolute_uri(
            reverse(
                "extension_payment_success" if is_extension else "payment_confirmation"
            )
        )
        return JsonResponse(
            booking_payment_service.attach_payment_method(
                payment_intent_id=payment_intent_id,
                payment_method_id=payment_method_id,
                return_url=return_url,
                is_extension=is_extension,
            )
        )
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid request data format."}, status=400)
    except PayMongoError as exc:
        return JsonResponse(
            {"error": f"Payment Gateway Error: {exc.message}"}, status=400
        )
    except Exception as exc:
        logger.exception("Unexpected Error in attach_payment_method")
        return JsonResponse({"error": str(exc)}, status=500)


def _render_failed(request, message, **context):
    ctx = {"message": message}
    ctx.update(context)
    return render(request, "bookings/partials/payment_failed.html", ctx)


def payment_success(request):
    """Confirm and fulfill successful customer payment from redirect callback."""
    payment_intent_id = request.GET.get("payment_intent_id")
    if not payment_intent_id:
        add_message(
            request,
            "Payment information missing. Cannot confirm status.",
            level="error",
        )
        return _render_failed(request, "Missing payment intent ID.")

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


@csrf_exempt
def extension_payment_success(request):
    """Confirm and fulfill successful extension payment from redirect callback."""
    payment_intent_id = request.GET.get("payment_intent_id")
    if not payment_intent_id:
        add_message(request, "Missing payment information.", level="error")
        return redirect("booking_list")

    try:
        success, message, extension = booking_payment_service.confirm_extension_payment(
            payment_intent_id
        )
        add_message(request, message, level="success" if success else "error")
        return redirect("booking_list")
    except BookingExtension.DoesNotExist:
        add_message(request, "Extension record not found.", level="error")
        return redirect("booking_list")
    except PayMongoError as exc:
        add_message(
            request,
            f"Payment verification error: {exc.message}. Please contact support.",
            level="error",
        )
        return redirect("booking_list")
    except Exception:
        logger.exception("Extension payment confirmation error")
        add_message(
            request,
            "An error occurred. Please contact support if payment was deducted.",
            level="error",
        )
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
