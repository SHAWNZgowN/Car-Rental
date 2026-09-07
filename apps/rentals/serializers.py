"""
Serializers for the rentals app.
"""

from rest_framework import serializers

from apps.rentals.models import Car, CarInstance, Driver


class CarInstanceSerializer(serializers.ModelSerializer):
    """Serializer for individual vehicle instances."""

    class Meta:
        model = CarInstance
        fields = [
            "id",
            "car",
            "plate_number",
            "status",
            "mileage",
            "notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class CarSerializer(serializers.ModelSerializer):
    """Serializer for car catalog items."""

    class Meta:
        model = Car
        fields = [
            "id",
            "name",
            "brand",
            "image",
            "fuel_type",
            "transmission",
            "category",
            "seats",
            "price",
            "status",
            "driver_available",
            "driver_price_per_day",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class DriverSerializer(serializers.ModelSerializer):
    """Serializer for driver pool members."""

    class Meta:
        model = Driver
        fields = [
            "id",
            "first_name",
            "last_name",
            "phone_number",
            "status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
