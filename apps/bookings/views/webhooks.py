"""PayMongo webhook event handlers for the bookings app."""

import json
import logging

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from ..models import PayMongoWebhookEvent
from ..services.paymongo_service import PayMongoError

logger = logging.getLogger(__name__)


def process_paymongo_webhook(request, *, verify_fn, on_paid, on_failed):
    """Core webhook processor allowing caller to supply verification and handler callbacks."""
    signature_header = request.headers.get("Paymongo-Signature", "")
    try:
        event_data = verify_fn(
            payload=request.body,
            signature_header=signature_header,
            webhook_secret=settings.PAYMONGO_WEBHOOK_SECRET,
        )
    except PayMongoError as exc:
        logger.warning("Webhook signature verification failed: %s", exc)
        return HttpResponse(status=401)
    except json.JSONDecodeError as exc:
        logger.error("Webhook JSON parse error: %s", exc)
        return HttpResponse(status=400)

    try:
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

        with transaction.atomic():
            if event_id:
                _, created = PayMongoWebhookEvent.objects.get_or_create(
                    event_id=event_id,
                    defaults={
                        "event_type": event_type or "",
                        "payment_intent_id": payment_intent_id or "",
                    },
                )
                if not created:
                    logger.info("Duplicate webhook event %s ignored", event_id)
                    return HttpResponse(status=200)

            if not payment_intent_id:
                logger.warning(
                    "Webhook event %s has no payment_intent_id, skipping", event_id
                )
                return HttpResponse(status=200)

            if event_type == "payment.paid":
                on_paid(payment_intent_id, payment_attributes)
            elif event_type == "payment.failed":
                on_failed(payment_intent_id, payment_attributes)
            else:
                logger.info("Unhandled webhook event type: %s", event_type)
        return HttpResponse(status=200)
    except json.JSONDecodeError as exc:
        logger.error("Webhook JSON parse error: %s", exc)
        return HttpResponse(status=400)
    except Exception:
        logger.exception("Webhook processing error")
        return HttpResponse(status=500)


@csrf_exempt
@require_POST
def paymongo_webhook(request):
    """Direct entry point for PayMongo webhook delegating to payments handlers."""
    from apps.bookings.views import payments

    return process_paymongo_webhook(
        request,
        verify_fn=payments.booking_payment_service.verify_and_parse_webhook,
        on_paid=payments.handle_payment_paid,
        on_failed=payments.handle_payment_failed,
    )
