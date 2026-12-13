"""PayMongo HTTP Gateway client handling direct REST API interactions."""

from __future__ import annotations

import hashlib
import hmac
import logging
import threading
import time
from typing import Any

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


class PayMongoError(Exception):
    """Custom exception for PayMongo API errors."""

    def __init__(
        self,
        message: str,
        code: str | None = None,
        status: int | None = None,
        errors: list[dict[str, Any]] | None = None,
    ):
        self.message = message
        self.code = code
        self.status = status
        self.errors = errors or []
        super().__init__(self.message)

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}" if self.code else self.message


class PayMongoGateway:
    """Low-level HTTP gateway client interacting with PayMongo REST API."""

    BASE_URL = "https://api.paymongo.com/v1"
    DEFAULT_TIMEOUT = (5, 15)

    def __init__(self, secret_key: str | None = None):
        self.secret_key = secret_key or getattr(settings, "PAYMONGO_SECRET_KEY", None)
        if not self.secret_key:
            logger.warning("PayMongo secret key not configured!")

        self._local = threading.local()

    @property
    def session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update(
                {
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                }
            )
            self._local.session = sess
        return sess

    @property
    def auth(self) -> tuple[str, str]:
        return (self.secret_key or "", "")

    def _make_request(
        self,
        method: str,
        endpoint: str,
        data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.BASE_URL}{endpoint}"
        payload = {"data": {"attributes": data}} if data else None

        try:
            logger.debug("PayMongo %s %s: %s", method, endpoint, payload)
            response = self.session.request(
                method=method,
                url=url,
                json=payload,
                params=params,
                auth=self.auth,
                timeout=getattr(settings, "PAYMONGO_REQUEST_TIMEOUT", self.DEFAULT_TIMEOUT),
            )
            response_data = response.json()
            logger.debug(
                "PayMongo response (%s): %s", response.status_code, response_data
            )

            if not response.ok or "errors" in response_data:
                errors = response_data.get("errors", [])
                if errors:
                    first = errors[0]
                    raise PayMongoError(
                        message=first.get("detail", "Unknown PayMongo error"),
                        code=first.get("code"),
                        status=response.status_code,
                        errors=errors,
                    )
                raise PayMongoError(
                    message=f"PayMongo API error: {response.status_code}",
                    status=response.status_code,
                )

            return response_data
        except requests.exceptions.Timeout as exc:
            logger.error("PayMongo request timeout: %s", endpoint)
            raise PayMongoError(
                "Payment service timeout. Please try again.", code="timeout"
            ) from exc
        except requests.exceptions.ConnectionError as exc:
            logger.error("PayMongo connection error: %s", exc)
            raise PayMongoError(
                "Unable to connect to payment service.", code="connection_error"
            ) from exc
        except requests.exceptions.RequestException as exc:
            logger.error("PayMongo request error: %s", exc)
            raise PayMongoError(
                "Payment service error. Please try again.", code="request_error"
            ) from exc

    def create_payment_intent(
        self,
        amount: int,
        description: str = "",
        payment_methods: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        statement_descriptor: str | None = None,
        currency: str = "PHP",
    ) -> dict[str, Any]:
        if payment_methods is None:
            payment_methods = ["gcash"]

        data: dict[str, Any] = {
            "amount": amount,
            "currency": currency,
            "payment_method_allowed": payment_methods,
        }
        if description:
            data["description"] = description
        if statement_descriptor:
            data["statement_descriptor"] = statement_descriptor
        if metadata:
            data["metadata"] = {k: str(v) for k, v in metadata.items()}

        response = self._make_request("POST", "/payment_intents", data)
        intent = response.get("data", {})
        attributes = intent.get("attributes", {})

        return {
            "id": intent.get("id"),
            "type": intent.get("type"),
            "client_key": attributes.get("client_key"),
            "status": attributes.get("status"),
            "amount": attributes.get("amount"),
            "currency": attributes.get("currency"),
            "description": attributes.get("description"),
            "next_action": attributes.get("next_action"),
            "metadata": attributes.get("metadata"),
        }

    def retrieve_payment_intent(self, payment_intent_id: str) -> dict[str, Any]:
        response = self._make_request("GET", f"/payment_intents/{payment_intent_id}")
        intent = response.get("data", {})
        attributes = intent.get("attributes", {})

        return {
            "id": intent.get("id"),
            "type": intent.get("type"),
            "client_key": attributes.get("client_key"),
            "status": attributes.get("status"),
            "amount": attributes.get("amount"),
            "currency": attributes.get("currency"),
            "description": attributes.get("description"),
            "next_action": attributes.get("next_action"),
            "payments": attributes.get("payments", []),
            "metadata": attributes.get("metadata"),
        }

    def attach_payment_method(
        self,
        payment_intent_id: str,
        payment_method_id: str,
        return_url: str | None = None,
    ) -> dict[str, Any]:
        data: dict[str, Any] = {"payment_method": payment_method_id}
        if return_url:
            data["return_url"] = return_url

        response = self._make_request(
            "POST", f"/payment_intents/{payment_intent_id}/attach", data
        )
        intent = response.get("data", {})
        attributes = intent.get("attributes", {})

        return {
            "id": intent.get("id"),
            "status": attributes.get("status"),
            "next_action": attributes.get("next_action"),
            "payments": attributes.get("payments", []),
        }

    def verify_webhook_signature(
        self, payload: bytes, signature_header: str, webhook_secret: str
    ) -> bool:
        if not webhook_secret or not webhook_secret.strip():
            raise PayMongoError(
                "Webhook secret is not configured", code="missing_webhook_secret"
            )

        parts = {}
        for part in signature_header.split(","):
            key, _, value = part.partition("=")
            parts[key.strip()] = value.strip()

        timestamp = parts.get("t")
        try:
            ts_int = int(timestamp or "")
        except ValueError as exc:
            raise PayMongoError(
                "Invalid webhook timestamp", code="invalid_timestamp"
            ) from exc

        tolerance = getattr(settings, "PAYMONGO_WEBHOOK_TOLERANCE_SECONDS", 300)
        if abs(int(time.time()) - ts_int) > tolerance:
            raise PayMongoError(
                "Webhook timestamp outside tolerance window", code="stale_timestamp"
            )

        secret_key = getattr(settings, "PAYMONGO_SECRET_KEY", None) or self.secret_key or ""
        is_live = bool(getattr(settings, "PAYMONGO_LIVE_MODE", False)) or secret_key.startswith("sk_live_")
        signature = parts.get("li") if is_live else parts.get("te")
        if not signature:
            raise PayMongoError(
                "Invalid webhook signature format", code="invalid_signature"
            )

        signed_payload = f"{timestamp}.{payload.decode('utf-8')}"
        expected = hmac.new(
            webhook_secret.encode("utf-8"),
            signed_payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(signature, expected):
            raise PayMongoError(
                "Webhook signature verification failed", code="signature_mismatch"
            )
        return True
