from datetime import datetime

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.bookings.helpers import (
    assign_car_instance_to_booking,
    generate_receipt_for_booking,
)
from apps.bookings.models import Booking, PickupLocation
from apps.bookings.services.pricing import BookingPricingService
from apps.rentals.models import Car, CarInstance, Driver
from config.utils.sanitizers import normalize_facebook_url


def build_pos_page_context():
    return {
        "page_title": "Cashier Station",
        "active_tab": "pos",
        "drivers": Driver.objects.filter(status=Driver.Status.AVAILABLE),
    }


def get_available_cars_for_range(start_date, end_date):
    blocking = list(
        Booking.objects.blocking_overlap(start_date, end_date).values(
            "car_id", "car_instance_id", "blocks_car_instance_id"
        )
    )
    held_instance_ids = {
        b["car_instance_id"] for b in blocking if b["car_instance_id"]
    } | {
        b["blocks_car_instance_id"] for b in blocking if b["blocks_car_instance_id"]
    }
    unassigned_blocking_by_car: dict[int, int] = {}
    for b in blocking:
        if not b["car_instance_id"] and not b["blocks_car_instance_id"]:
            unassigned_blocking_by_car[b["car_id"]] = (
                unassigned_blocking_by_car.get(b["car_id"], 0) + 1
            )

    cars = Car.objects.annotate(
        free_instances=Count(
            "instances",
            filter=Q(instances__status=CarInstance.Status.AVAILABLE)
            & ~Q(instances__pk__in=held_instance_ids),
            distinct=True,
        )
    ).filter(free_instances__gt=0)

    available_cars = []
    for car in cars:
        if car.free_instances - unassigned_blocking_by_car.get(car.id, 0) <= 0:
            continue
        available_cars.append(
            {
                "id": car.id,
                "name": car.name,
                "category_display": (
                    car.get_category_display()
                    if hasattr(car, "get_category_display")
                    else car.category
                ),
                "image_url": (
                    car.image.url
                    if car.image
                    else "/static/images/placeholder-car.jpg"
                ),
                "daily_rate": car.price,
            }
        )

    return available_cars


def build_pos_pricing_context(car, start_date, end_date, with_driver):
    pricing = BookingPricingService.calculate_costs(
        car,
        {
            "pickup_date": start_date.isoformat(),
            "return_date": end_date.isoformat(),
            "with_driver": with_driver,
            "payment_method": Booking.PaymentMethod.COUNTER_PAYMENT,
        },
    )

    return {
        "pricing_ready": True,
        "car": car,
        "num_days": pricing["number_of_days"],
        "daily_rate": car.price,
        "subtotal": pricing["total_price"],
        "driver_fee": pricing["driver_fee"],
        "convenience_fee": pricing["convenience_fee"],
        "grand_total": pricing["grand_total"],
        "with_driver": with_driver,
    }


def get_available_drivers_for_range(start_date=None, end_date=None):
    if start_date and end_date:
        return Driver.get_available_drivers(start_date, end_date)
    return Driver.objects.filter(status=Driver.Status.AVAILABLE)


@transaction.atomic
def create_pos_booking_from_payload(data, processed_by):
    guest_name = data.get("guest_name", "").strip()
    guest_contact = data.get("guest_contact", "").strip()
    guest_license = data.get("guest_license", "").strip()
    guest_facebook_raw = data.get("guest_facebook", "").strip()
    guest_facebook = None
    if guest_facebook_raw:
        guest_facebook = normalize_facebook_url(guest_facebook_raw)
        if not guest_facebook:
            raise ValueError("Invalid Facebook link or username")

    car_id = data.get("car_id")
    start_date_str = data.get("start_date")
    pickup_time_str = data.get("pickup_time", "08:00")
    end_date_str = data.get("end_date")

    with_driver_raw = data.get("with_driver")
    with_driver = False
    if isinstance(with_driver_raw, bool):
        with_driver = with_driver_raw
    elif with_driver_raw == "on" or with_driver_raw == "true":
        with_driver = True

    driver_id = data.get("driver_id")

    errors = []
    if not guest_name:
        errors.append("Guest name is required")
    if not guest_contact:
        errors.append("Contact number is required")
    if not car_id:
        errors.append("Please select a car")
    if not start_date_str or not end_date_str:
        errors.append("Please select pickup and return dates")
    if errors:
        raise ValueError("\n".join(errors))

    try:
        pickup_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
        return_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
        pickup_time = datetime.strptime(pickup_time_str, "%H:%M").time()
    except ValueError as exc:
        raise ValueError("Invalid date/time format") from exc

    try:
        car = Car.objects.select_for_update().get(pk=car_id)
    except Car.DoesNotExist as exc:
        raise ValueError("Selected car not found") from exc

    if pickup_date < timezone.localdate():
        raise ValueError("Pickup date cannot be in the past")

    if return_date < pickup_date:
        raise ValueError("Return date must be on or after pickup date")

    num_days = (return_date - pickup_date).days
    if num_days == 0:
        num_days = 1

    pickup_location = PickupLocation.get_rental_office()

    booking = Booking(
        user=None,
        car=car,
        pickup_date=pickup_date,
        return_date=return_date,
        pickup_time=pickup_time,
        pickup_location=pickup_location,
        payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
        with_driver=with_driver,
        driver=None,
        daily_rate=car.price,
        number_of_days=num_days,
        status=Booking.Status.APPROVED,
        guest_name=guest_name,
        guest_contact=guest_contact,
        guest_license_number=guest_license,
        guest_facebook=guest_facebook if guest_facebook else None,
        processed_by=processed_by,
    )
    booking.save()

    success, message = assign_car_instance_to_booking(booking)
    if not success:
        raise ValueError(f"Failed to assign vehicle: {message}")

    driver = None
    if with_driver and driver_id:
        try:
            driver = Driver.objects.select_for_update().get(pk=driver_id)
        except Driver.DoesNotExist as exc:
            raise ValueError("Selected driver not found") from exc
        if not driver.is_available_for_dates(
            pickup_date, return_date, exclude_booking_pk=booking.pk
        ):
            raise ValueError("Selected driver is not available for these dates")
        booking.driver = driver
        booking.save(update_fields=["driver", "updated_at"])
        driver.status = Driver.Status.UNAVAILABLE
        driver.save(update_fields=["status"])

    payment = generate_receipt_for_booking(booking)
    booking.status = Booking.Status.PAID
    booking.save(update_fields=["status", "updated_at"])
    return booking, payment
