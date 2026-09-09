"""
Serializers for the bookings app.
"""

from rest_framework import serializers

from apps.bookings.models import Booking, BookingExtension, Payment


class BookingSerializer(serializers.ModelSerializer):
    """Serializer for booking instances and intake submissions."""

    class Meta:
        model = Booking
        fields = [
            "id",
            "user",
            "car",
            "car_instance",
            "pickup_date",
            "return_date",
            "pickup_time",
            "pickup_location",
            "payment_method",
            "with_driver",
            "daily_rate",
            "number_of_days",
            "total_price",
            "convenience_fee",
            "driver_fee",
            "grand_total",
            "penalty_amount",
            "status",
            "penalty_status",
            "is_advance_booking",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "car_instance",
            "daily_rate",
            "driver_fee",
            "total_price",
            "convenience_fee",
            "grand_total",
            "penalty_amount",
            "status",
            "penalty_status",
            "is_advance_booking",
            "created_at",
            "updated_at",
        ]


class BookingExtensionSerializer(serializers.ModelSerializer):
    """Serializer for booking extension records."""

    class Meta:
        model = BookingExtension
        fields = [
            "id",
            "booking",
            "previous_return_date",
            "new_return_date",
            "number_of_days",
            "subtotal",
            "driver_fee",
            "convenience_fee",
            "total",
            "status",
            "payment_intent_id",
            "receipt_number",
            "reserved_until",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "subtotal",
            "driver_fee",
            "convenience_fee",
            "total",
            "status",
            "payment_intent_id",
            "receipt_number",
            "reserved_until",
            "created_at",
            "updated_at",
        ]


class PaymentSerializer(serializers.ModelSerializer):
    """Serializer for booking payment transactions."""

    class Meta:
        model = Payment
        fields = [
            "id",
            "booking",
            "amount",
            "status",
            "payment_intent_id",
            "payment_method_id",
            "receipt_number",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "amount",
            "status",
            "payment_intent_id",
            "receipt_number",
            "created_at",
            "updated_at",
        ]


class PaymentIntentRequestSerializer(serializers.Serializer):
    """Serializer for validating payment intent creation requests."""

    booking_id = serializers.IntegerField(min_value=1)


class AttachPaymentMethodSerializer(serializers.Serializer):
    """Serializer for validating payment method attachment requests."""

    payment_intent_id = serializers.CharField(max_length=255)
    payment_method_id = serializers.CharField(max_length=255)


class BookingFilterSerializer(serializers.Serializer):
    """Serializer for validating query parameters in booking search and filter endpoints."""

    tab = serializers.ChoiceField(
        choices=["recent", "advance", "history"],
        required=False,
        allow_blank=True,
    )
    status = serializers.ChoiceField(
        choices=Booking.Status.choices,
        required=False,
        allow_blank=True,
    )
    search = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
    )
    pickup_date_from = serializers.DateField(required=False, allow_null=True)
    pickup_date_to = serializers.DateField(required=False, allow_null=True)
    return_date_from = serializers.DateField(required=False, allow_null=True)
    return_date_to = serializers.DateField(required=False, allow_null=True)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
