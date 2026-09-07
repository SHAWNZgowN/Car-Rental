import json
import logging
import traceback
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.admin_panel.models import Notification
from config.utils.messages import add_message
from ..models import Booking, BookingExtension, Payment
from ..services.assignment import assign_car_instance_to_booking
from ..services.extensions import finalize_extension
from ..services.payment_events import handle_payment_failed, handle_payment_paid
from ..services.paymongo_service import PayMongoError, paymongo


logger = logging.getLogger(__name__)


@csrf_exempt
@require_POST
def create_payment_intent(request, booking_id):
    try:
        booking = get_object_or_404(Booking, pk=booking_id, user=request.user)

        if booking.payment_method != Booking.PaymentMethod.ONLINE_PAYMENT:
            logger.warning("Attempt to create PI for non-online payment booking: %s", booking_id)
            return JsonResponse({"error": "Booking is not for online payment."}, status=400)

        existing_payment = Payment.objects.filter(booking=booking).first()
        if existing_payment and existing_payment.status != Payment.PaymentStatus.FAILED:
            logger.info(
                "Payment Intent already exists for booking %s: %s",
                booking_id,
                existing_payment.payment_intent_id,
            )

        amount = int(booking.grand_total * 100)
        if amount <= 0:
            logger.error("Invalid amount calculated for booking %s: %s", booking_id, amount)
            return JsonResponse({"error": "Invalid payment amount."}, status=400)

        intent_result = paymongo.create_payment_intent(
            amount=amount,
            description=f"Rental Booking #{booking.id} - {booking.car.name}",
            payment_methods=["gcash"],
            statement_descriptor="YourRentalCoName",
            metadata={
                "booking_id": str(booking.id),
                "user_id": str(request.user.id),
                "car_id": str(booking.car.id),
            },
        )

        Payment.objects.update_or_create(
            booking=booking,
            defaults={
                "amount": booking.grand_total,
                "status": intent_result.get("status", "unknown"),
                "payment_intent_id": intent_result["id"],
                "raw_response": None,
            },
        )

        return JsonResponse(
            {
                "payment_intent_id": intent_result["id"],
                "client_key": intent_result["client_key"],
                "next_action": intent_result.get("next_action"),
            }
        )
    except PayMongoError as exc:
        logger.error(
            "PayMongo API Error creating intent for booking %s: %s",
            booking_id,
            exc,
            exc_info=True,
        )
        return JsonResponse({"error": f"Payment Gateway Error: {exc.message}"}, status=400)
    except Exception as exc:
        logger.error(
            "Unexpected Error creating intent for booking %s: %s",
            booking_id,
            exc,
            exc_info=True,
        )
        traceback.print_exc()
        return JsonResponse(
            {"error": "An internal server error occurred while initiating payment."},
            status=500,
        )


@csrf_exempt
@require_POST
def attach_payment_method(request):
    payment_intent_id = None
    try:
        raw_body = request.body.decode("utf-8")
        logger.debug("Attach request raw body: %s", raw_body)

        data = json.loads(raw_body)
        payment_intent_id = data.get("payment_intent_id")
        payment_method_id = data.get("payment_method_id")

        if not payment_intent_id or not payment_method_id:
            logger.error("Missing payment_intent_id or payment_method_id in attach request")
            return JsonResponse({"error": "Missing required payment identifiers."}, status=400)

        is_extension = BookingExtension.objects.filter(
            payment_intent_id=payment_intent_id
        ).exists()
        return_url = request.build_absolute_uri(
            reverse("extension_payment_success" if is_extension else "payment_confirmation")
        )

        attach_result = paymongo.attach_payment_method(
            payment_intent_id=payment_intent_id,
            payment_method_id=payment_method_id,
            return_url=return_url,
        )

        if not is_extension:
            try:
                payment = Payment.objects.get(payment_intent_id=payment_intent_id)
                payment.payment_method_id = payment_method_id
                payment.status = attach_result.get("status", "unknown")
                payment.save()
            except Payment.DoesNotExist:
                logger.warning(
                    "Payment record not found for PI %s during attach update.",
                    payment_intent_id,
                )

        return JsonResponse(
            {
                "status": attach_result.get("status", "unknown"),
                "next_action": attach_result.get("next_action"),
            }
        )
    except json.JSONDecodeError:
        logger.error("Invalid JSON received in attach_payment_method request body", exc_info=True)
        return JsonResponse({"error": "Invalid request data format."}, status=400)
    except PayMongoError as exc:
        logger.error(
            "PayMongo API Error attaching PM to PI %s: %s",
            payment_intent_id,
            exc,
            exc_info=True,
        )
        return JsonResponse({"error": f"Payment Gateway Error: {exc.message}"}, status=400)
    except Exception as exc:
        logger.error(
            "Unexpected Error in attach_payment_method for PI %s: %s",
            payment_intent_id,
            exc,
            exc_info=True,
        )
        traceback.print_exc()
        return JsonResponse({"error": str(exc)}, status=500)


def payment_success(request):
    payment_intent_id = request.GET.get("payment_intent_id")
    logger.info("Payment confirmation requested for PI: %s", payment_intent_id)

    if not payment_intent_id:
        add_message(
            request,
            "Payment information missing. Cannot confirm status.",
            level="error",
        )
        return render(
            request,
            "bookings/payment_failed.html",
            {"message": "Missing payment intent ID."},
        )

    payment = None
    booking = None

    try:
        intent_result = paymongo.retrieve_payment_intent(payment_intent_id)
        status = intent_result["status"]

        payment, created = Payment.objects.update_or_create(
            payment_intent_id=payment_intent_id,
            defaults={"status": status},
        )
        if created:
            logger.warning(
                "Created new Payment record for PI %s during confirmation.",
                payment_intent_id,
            )

        booking = payment.booking if payment else None

        if status == "succeeded":
            if not booking:
                add_message(
                    request,
                    "Payment succeeded but could not link to booking.",
                    level="error",
                )
                return render(
                    request,
                    "bookings/payment_failed.html",
                    {"message": "Payment verification error. Please contact support.", "payment": payment},
                )

            if not payment.receipt_number:
                payment.receipt_number = uuid.uuid4()
                payment.save(update_fields=["receipt_number", "status"])

            if not booking.car_instance:
                success, message = assign_car_instance_to_booking(booking)
                if not success:
                    add_message(
                        request,
                        f"Payment successful but instance assignment failed: {message}. Please contact support.",
                        level="error",
                    )
                    return render(
                        request,
                        "bookings/partials/payment_failed.html",
                        {
                            "message": f"Payment succeeded but instance assignment failed: {message}",
                            "payment": payment,
                            "booking": booking,
                        },
                    )

            if booking.status != Booking.Status.PAID:
                booking.status = Booking.Status.PAID
                booking.save(update_fields=["status"])

                admins = User.objects.filter(is_staff=True)
                for admin in admins:
                    Notification.objects.create(
                        user=admin,
                        message=f"Payment for booking #{booking.id} was successful.",
                        link=f"/admin_panel/adminBookings/?tab=pickups&highlight={booking.id}",
                    )

            add_message(request, "Payment successful! Your booking is confirmed.", level="success")

            total_extension_cost = Decimal("0.00")
            if booking.extensions.exists():
                for extension in booking.extensions.filter(status="paid"):
                    total_extension_cost += extension.total

            context = {
                "payment": payment,
                "booking": booking,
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

        if status in ["processing", "awaiting_payment_method", "awaiting_next_action"]:
            add_message(
                request,
                f"Payment is still processing (status: {status}). Please wait or check back.",
                level="error",
            )
            return render(
                request,
                "bookings/partials/payment_failed.html",
                {
                    "title": "Payment Processing",
                    "message": "Your payment is currently being processed.",
                    "details": f"The current status is '{status}'. This might take a moment. Please wait or check your booking details page later for the final status.",
                    "payment_intent_id": payment_intent_id,
                    "is_pending_status": True,
                },
            )

        add_message(request, f"Payment was not successful (status: {status}).", level="error")
        return render(
            request,
            "bookings/partials/payment_failed.html",
            {
                "message": f"Payment not successful. Status: {status}",
                "payment": payment,
                "booking": booking,
            },
        )
    except PayMongoError as exc:
        logger.error("PayMongo Error retrieving PI %s: %s", payment_intent_id, exc, exc_info=True)
        add_message(request, f"Error verifying payment: {exc.message}", level="error")
        return render(
            request,
            "bookings/partials/payment_failed.html",
            {"message": f"Error from Payment Gateway: {exc.message}", "payment": payment},
        )
    except Exception as exc:
        logger.error(
            "Unexpected Error in payment_success for PI %s: %s",
            payment_intent_id,
            exc,
            exc_info=True,
        )
        add_message(
            request,
            "An unexpected error occurred while verifying your payment.",
            level="error",
        )
        return render(
            request,
            "bookings/partials/payment_failed.html",
            {"message": "An internal error occurred.", "payment": payment, "booking": booking},
        )


@csrf_exempt
def extension_payment_success(request):
    payment_intent_id = request.GET.get("payment_intent_id")
    if not payment_intent_id:
        add_message(request, "Missing payment information.", level="error")
        return redirect("booking_list")

    try:
        extension = BookingExtension.objects.select_related("booking").get(
            payment_intent_id=payment_intent_id
        )
        if extension.status == BookingExtension.Status.PAID:
            add_message(request, "Extension payment already confirmed!", level="error")
            return redirect("booking_list")

        intent_result = paymongo.retrieve_payment_intent(payment_intent_id)
        status = intent_result["status"]
        if status == "succeeded":
            finalized_extension = finalize_extension(extension.id, payment_intent_id)
            add_message(
                request,
                f"Booking extended successfully! New return date: {finalized_extension.new_return_date.strftime('%B %d, %Y')}",
                level="success",
            )
        else:
            add_message(
                request,
                f"Payment status is '{status}'. Please wait for confirmation.",
                level="error",
            )
        return redirect("booking_list")
    except BookingExtension.DoesNotExist:
        add_message(request, "Extension record not found.", level="error")
        return redirect("booking_list")
    except PayMongoError as exc:
        logger.error(
            "PayMongo error verifying extension payment: %s", exc, exc_info=True
        )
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
    signature_header = request.headers.get("Paymongo-Signature", "")
    raw_body = request.body

    try:
        paymongo.verify_webhook_signature(
            payload=raw_body,
            signature_header=signature_header,
            webhook_secret=settings.PAYMONGO_WEBHOOK_SECRET,
        )
    except PayMongoError as exc:
        logger.warning("Webhook signature verification failed: %s", exc)
        return HttpResponse(status=401)

    try:
        event_data = json.loads(raw_body)
        event_type = event_data.get("data", {}).get("attributes", {}).get("type")
        event_id = event_data.get("data", {}).get("id")
        payment_attributes = (
            event_data.get("data", {})
            .get("attributes", {})
            .get("data", {})
            .get("attributes", {})
        )
        payment_intent_id = payment_attributes.get("payment_intent_id")

        logger.info(
            "Webhook received: %s (event_id=%s, pi=%s)",
            event_type,
            event_id,
            payment_intent_id,
        )

        if not payment_intent_id:
            logger.warning("Webhook event %s has no payment_intent_id, skipping", event_id)
            return HttpResponse(status=200)

        if event_type == "payment.paid":
            handle_payment_paid(payment_intent_id, payment_attributes)
        elif event_type == "payment.failed":
            handle_payment_failed(payment_intent_id, payment_attributes)
        else:
            logger.info("Unhandled webhook event type: %s", event_type)
        return HttpResponse(status=200)
    except json.JSONDecodeError as exc:
        logger.error("Webhook JSON parse error: %s", exc)
        return HttpResponse(status=400)
    except Exception:
        logger.exception("Webhook processing error")
        return HttpResponse(status=200)
