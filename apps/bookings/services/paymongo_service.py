"""
PayMongo Payment Service
========================
Handles all PayMongo REST API interactions using direct HTTP requests.
Replaces deprecated paymongo SDK with clean, maintainable service layer.

API Reference: https://developers.paymongo.com/reference
"""

import requests
import logging
import hmac
import hashlib
from typing import Optional, Dict, Any, Tuple, List
from django.conf import settings

logger = logging.getLogger(__name__)


class PayMongoError(Exception):
    """
    Custom exception for PayMongo API errors.
    
    Attributes:
        message: Human-readable error message
        code: PayMongo error code (e.g., 'parameter_invalid')
        status: HTTP status code from the API response
        errors: List of error details from PayMongo response
    """
    def __init__(
        self, 
        message: str, 
        code: str = None, 
        status: int = None,
        errors: List[Dict] = None
    ):
        self.message = message
        self.code = code
        self.status = status
        self.errors = errors or []
        super().__init__(self.message)

    def __str__(self):
        if self.code:
            return f"[{self.code}] {self.message}"
        return self.message


class PayMongoService:
    """
    PayMongo API client using direct HTTP requests.
    
    Usage:
        from apps.bookings.services.paymongo_service import paymongo, PayMongoError
        
        try:
            result = paymongo.create_payment_intent(
                amount=15000,  # in centavos
                description="Booking #123",
                payment_methods=["gcash"]
            )
            print(result["id"], result["client_key"])
        except PayMongoError as e:
            print(f"Payment error: {e}")
    """
    
    BASE_URL = "https://api.paymongo.com/v1"
    
    def __init__(self, secret_key: str = None):
        """
        Initialize the PayMongo service.
        
        Args:
            secret_key: PayMongo secret API key. Defaults to settings.PAYMONGO_SECRET_KEY
        """
        self.secret_key = secret_key or getattr(settings, 'PAYMONGO_SECRET_KEY', None)
        if not self.secret_key:
            logger.warning("PayMongo secret key not configured!")
        
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
    
    @property
    def auth(self) -> Tuple[str, str]:
        """HTTP Basic Auth tuple (secret_key, empty_password)."""
        return (self.secret_key, "")
    
    def _make_request(
        self, 
        method: str, 
        endpoint: str, 
        data: Dict = None,
        params: Dict = None
    ) -> Dict[str, Any]:
        """
        Make an authenticated request to PayMongo API.
        
        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint path (e.g., "/payment_intents")
            data: Request body data (will be wrapped in {"data": {"attributes": ...}})
            params: Query parameters
            
        Returns:
            Parsed JSON response data
            
        Raises:
            PayMongoError: If the API returns an error response
        """
        url = f"{self.BASE_URL}{endpoint}"
        
        # Wrap data in PayMongo's expected structure
        payload = None
        if data:
            payload = {
                "data": {
                    "attributes": data
                }
            }
        
        try:
            logger.debug(f"PayMongo {method} {endpoint}: {payload}")
            
            response = self.session.request(
                method=method,
                url=url,
                json=payload,
                params=params,
                auth=self.auth,
                timeout=30
            )
            
            response_data = response.json()
            logger.debug(f"PayMongo response ({response.status_code}): {response_data}")
            
            # Check for API errors
            if not response.ok or "errors" in response_data:
                errors = response_data.get("errors", [])
                if errors:
                    first_error = errors[0]
                    raise PayMongoError(
                        message=first_error.get("detail", "Unknown PayMongo error"),
                        code=first_error.get("code"),
                        status=response.status_code,
                        errors=errors
                    )
                else:
                    raise PayMongoError(
                        message=f"PayMongo API error: {response.status_code}",
                        status=response.status_code
                    )
            
            return response_data
            
        except requests.exceptions.Timeout:
            logger.error(f"PayMongo request timeout: {endpoint}")
            raise PayMongoError(
                message="Payment service timeout. Please try again.",
                code="timeout"
            )
        except requests.exceptions.ConnectionError as e:
            logger.error(f"PayMongo connection error: {e}")
            raise PayMongoError(
                message="Unable to connect to payment service.",
                code="connection_error"
            )
        except requests.exceptions.RequestException as e:
            logger.error(f"PayMongo request error: {e}")
            raise PayMongoError(
                message="Payment service error. Please try again.",
                code="request_error"
            )

    def create_payment_intent(
        self,
        amount: int,
        description: str = "",
        payment_methods: List[str] = None,
        metadata: Dict = None,
        statement_descriptor: str = None,
        currency: str = "PHP"
    ) -> Dict[str, Any]:
        """
        Create a PayMongo Payment Intent.
        
        Args:
            amount: Amount in centavos (e.g., 10000 = ₱100.00)
            description: Payment description shown to customer
            payment_methods: Allowed payment methods (default: ["gcash"])
            metadata: Custom metadata dict (values must be strings)
            statement_descriptor: Text shown on customer statement
            currency: Currency code (default: "PHP")
            
        Returns:
            Dict with Payment Intent data including:
            - id: Payment Intent ID (e.g., "pi_xxxxx")
            - client_key: Key for client-side operations
            - status: Current status
            - next_action: Redirect info if applicable
            
        Raises:
            PayMongoError: If creation fails
        """
        if payment_methods is None:
            payment_methods = ["gcash"]
        
        data = {
            "amount": amount,
            "currency": currency,
            "payment_method_allowed": payment_methods,
        }
        
        if description:
            data["description"] = description
        if statement_descriptor:
            data["statement_descriptor"] = statement_descriptor
        if metadata:
            # Ensure all metadata values are strings
            data["metadata"] = {k: str(v) for k, v in metadata.items()}
        
        logger.info(f"Creating PaymentIntent: amount={amount}, description={description}")
        
        response = self._make_request("POST", "/payment_intents", data)
        
        # Extract the nested data
        intent_data = response.get("data", {})
        attributes = intent_data.get("attributes", {})
        
        result = {
            "id": intent_data.get("id"),
            "type": intent_data.get("type"),
            "client_key": attributes.get("client_key"),
            "status": attributes.get("status"),
            "amount": attributes.get("amount"),
            "currency": attributes.get("currency"),
            "description": attributes.get("description"),
            "next_action": attributes.get("next_action"),
            "metadata": attributes.get("metadata"),
        }
        
        logger.info(f"PaymentIntent created: {result['id']}, status={result['status']}")
        return result

    def retrieve_payment_intent(self, payment_intent_id: str) -> Dict[str, Any]:
        """
        Retrieve a Payment Intent by ID.
        
        Args:
            payment_intent_id: The Payment Intent ID (e.g., "pi_xxxxx")
            
        Returns:
            Dict with Payment Intent data
            
        Raises:
            PayMongoError: If retrieval fails or intent not found
        """
        logger.info(f"Retrieving PaymentIntent: {payment_intent_id}")
        
        response = self._make_request("GET", f"/payment_intents/{payment_intent_id}")
        
        intent_data = response.get("data", {})
        attributes = intent_data.get("attributes", {})
        
        result = {
            "id": intent_data.get("id"),
            "type": intent_data.get("type"),
            "client_key": attributes.get("client_key"),
            "status": attributes.get("status"),
            "amount": attributes.get("amount"),
            "currency": attributes.get("currency"),
            "description": attributes.get("description"),
            "next_action": attributes.get("next_action"),
            "payments": attributes.get("payments", []),
            "metadata": attributes.get("metadata"),
        }
        
        logger.info(f"PaymentIntent retrieved: {result['id']}, status={result['status']}")
        return result

    def attach_payment_method(
        self,
        payment_intent_id: str,
        payment_method_id: str,
        return_url: str = None
    ) -> Dict[str, Any]:
        """
        Attach a Payment Method to a Payment Intent.
        
        Args:
            payment_intent_id: The Payment Intent ID
            payment_method_id: The Payment Method ID (from client-side)
            return_url: URL to redirect after authorization (required for e-wallets)
            
        Returns:
            Dict with updated Payment Intent data including next_action for redirects
            
        Raises:
            PayMongoError: If attachment fails
        """
        data = {
            "payment_method": payment_method_id,
        }
        
        if return_url:
            data["return_url"] = return_url
        
        logger.info(f"Attaching PaymentMethod {payment_method_id} to PaymentIntent {payment_intent_id}")
        
        response = self._make_request(
            "POST", 
            f"/payment_intents/{payment_intent_id}/attach",
            data
        )
        
        intent_data = response.get("data", {})
        attributes = intent_data.get("attributes", {})
        
        result = {
            "id": intent_data.get("id"),
            "status": attributes.get("status"),
            "next_action": attributes.get("next_action"),
            "payments": attributes.get("payments", []),
        }
        
        logger.info(f"PaymentMethod attached. Status: {result['status']}")
        if result.get("next_action"):
            logger.debug(f"Next action: {result['next_action']}")
        
        return result

    def verify_webhook_signature(
        self,
        payload: bytes,
        signature_header: str,
        webhook_secret: str
    ) -> bool:
        """
        Verify a webhook signature from PayMongo.
        
        Args:
            payload: Raw request body bytes
            signature_header: Value of 'Paymongo-Signature' header
            webhook_secret: Your webhook signing secret
            
        Returns:
            True if signature is valid
            
        Raises:
            PayMongoError: If signature is invalid
        """
        # PayMongo signature format: t=timestamp,te=test_signature,li=live_signature
        parts = {}
        for part in signature_header.split(","):
            key, _, value = part.partition("=")
            parts[key] = value
        
        timestamp = parts.get("t")
        # Use 'li' for live mode, 'te' for test mode
        signature = parts.get("li") or parts.get("te")
        
        if not timestamp or not signature:
            raise PayMongoError(
                message="Invalid webhook signature format",
                code="invalid_signature"
            )
        
        # Compute expected signature
        signed_payload = f"{timestamp}.{payload.decode('utf-8')}"
        expected_signature = hmac.new(
            webhook_secret.encode("utf-8"),
            signed_payload.encode("utf-8"),
            hashlib.sha256
        ).hexdigest()
        
        if not hmac.compare_digest(signature, expected_signature):
            raise PayMongoError(
                message="Webhook signature verification failed",
                code="signature_mismatch"
            )
        
        return True


# Module-level singleton for convenience
paymongo = PayMongoService()
