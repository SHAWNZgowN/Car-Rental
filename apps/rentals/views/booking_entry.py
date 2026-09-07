from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from apps.rentals.models import Car
from apps.rentals.services.booking_entry import build_booking_entry_context, user_can_start_booking


@login_required
def book_car(request, car_id):
    """
    Checks for existing active bookings, then stores selected car details
    in session and renders the initial booking page.
    Requires user to be logged in.
    """
    car = get_object_or_404(Car, id=car_id)

    if not user_can_start_booking(request.user):
        messages.error(
            request,
            "You cannot make a new booking at this time. "
            "Please complete your existing booking or verify your account.",
        )
        return redirect("booking_list")

    context = build_booking_entry_context(request, car)
    return render(request, "bookings/bookings.html", context)
