from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from datetime import datetime
from .models import Booking
from rentals.models import Car
from users.models import Profile
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils.dateparse import parse_date
from django.db import transaction

# Create your views here.
@login_required
def booking(request):
    return render(request, 'bookings/bookings.html')

@login_required
def booking_list(request):
    bookings = Booking.objects.filter(user=request.user).order_by('-pickup_date')
    return render(request, 'bookings/booking-list.html', {'bookings': bookings})

@login_required
def checkout(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id)
    return render(request, 'bookings/checkout.html', {'booking': booking})

@login_required
def booking_step_1(request):
    if request.method == "POST":
        # Function to convert 24-hour time to 12-hour format with AM/PM
        def format_time_12_hour(time_str):
            if time_str:  # Ensure time is not None or empty
                return datetime.strptime(time_str, "%H:%M").strftime("%I:%M %p")
            return ""

        request.session["booking_details"] = {
            "pickup_date": request.POST.get("pickup_date"),
            "return_date": request.POST.get("return_date"),
            "pickup_time": format_time_12_hour(request.POST.get("pickup_time")),
            "return_time": format_time_12_hour(request.POST.get("return_time")),
            "pickup_location": request.POST.get("pickup_location"),
            "payment_method": request.POST.get("payment_method"),
        }
        return redirect("booking_step_2")  

    return render(request, "bookings/partials/booking_step_1.html")

@login_required
def booking_step_2(request):
    """
    Saves personal info in session and loads step 2 form.
    """
    if request.method == "POST":
        request.session["personal_info"] = {
            "first_name": request.POST.get("first_name"),
            "last_name": request.POST.get("last_name"),
            "fb_username": request.POST.get("fb_username"),
            "phone": request.POST.get("phone"),
        }
        request.session.modified = True
        return redirect("booking_summary")  

    return render(request, "bookings/partials/booking_step_2.html")


@login_required
def booking_summary(request):
    """
    Retrieves booking details and personal info from session,
    calculates number of days, total price, and applies a 2.6% convenience fee if applicable.
    """
    car = request.session.get("selected_car", {})
    booking_details = request.session.get("booking_details", {})
    personal_info = request.session.get("personal_info", {})

    # Extract dates from session and compute number of days
    pickup_date_str = booking_details.get("pickup_date", "")
    return_date_str = booking_details.get("return_date", "")

    number_of_days = 1  # Default to 1 day if no valid dates
    if pickup_date_str and return_date_str:
        try:
            pickup_date = datetime.strptime(pickup_date_str, "%Y-%m-%d").date()
            return_date = datetime.strptime(return_date_str, "%Y-%m-%d").date()
            number_of_days = max((return_date - pickup_date).days, 1)  # Ensure min 1 day
        except ValueError:
            print("Invalid date format in session")

    # Calculate total price
    price_per_day = float(car.get("price", 0))
    total_price = price_per_day * number_of_days

    # Determine if a convenience fee applies
    convenience_fee = 0
    if booking_details.get("payment_method") == "online payment":
        convenience_fee = round(total_price * 0.026, 2)  # 2.6% fee

    grand_total = total_price + convenience_fee

    # Store values in session
    request.session["booking_details"]["number_of_days"] = number_of_days
    request.session["booking_details"]["convenience_fee"] = convenience_fee
    request.session["booking_details"]["grand_total"] = grand_total
    request.session.modified = True

    return render(
        request,
        "bookings/partials/booking_summary.html",
        {
            "car": car,
            "booking_details": booking_details,
            "personal_info": personal_info,
            "number_of_days": number_of_days,
            "total_price": total_price,
            "convenience_fee": convenience_fee,
            "grand_total": grand_total,
        },
    )


@login_required
def submit_booking(request, car_id):
    car = get_object_or_404(Car, id=car_id)

    if car.status == Car.Status.BOOKED:
        messages.error(request, "This car is already booked.")
        return redirect('car_list')

    pickup_date = parse_date(request.POST.get('pickup_date', ''))
    return_date = parse_date(request.POST.get('return_date', ''))

    if not pickup_date or not return_date or pickup_date >= return_date:
        messages.error(request, "Invalid booking dates.")
        return redirect('car_list')

    existing_booking = Booking.objects.filter(
        user=request.user,
        status=Booking.Status.APPROVED,
        return_date__gte=pickup_date
    ).first()

    if existing_booking:
        messages.error(request, "You already have an active booking for this period.")
        return redirect('home')

    if request.method == 'POST':
        try:
            # Start a transaction
            with transaction.atomic():

                #User first name and last name
                

                # Update/Create Profile
                profile, created = Profile.objects.get_or_create(user=request.user)
                profile.fb_username = request.POST.get('fb_username')
                profile.phone = request.POST.get('phone')
                if 'valid_id_front' in request.FILES:
                    profile.valid_id_front = request.FILES['valid_id_front']
                if 'valid_id_back' in request.FILES:
                    profile.valid_id_back = request.FILES['valid_id_back']
                profile.save()

                # Create Booking
                booking = Booking.objects.create(
                    user=request.user,
                    car=car,
                    pickup_date=pickup_date,
                    return_date=return_date,
                    pickup_time=datetime.strptime(request.POST.get('pickup_time'), '%I:%M %p').time(),
                    return_time=datetime.strptime(request.POST.get('return_time'), '%I:%M %p').time(),
                    pickup_location=request.POST.get('pickup_location'),
                    payment_method=request.POST.get('payment_method'),
                    daily_rate=float(request.POST.get('daily_rate')),
                    number_of_days=int(request.POST.get('number_of_days', 1)),
                    total_price=float(request.POST.get('daily_rate')) * int(request.POST.get('number_of_days', 1)),
                    convenience_fee=float(request.POST.get('convenience_fee', 0)),
                    grand_total=(float(request.POST.get('daily_rate')) * int(request.POST.get('number_of_days', 1)) + float(request.POST.get('convenience_fee', 0))),
                    status=Booking.Status.PENDING
                )

                # Update Car status
                car.status = Car.Status.BOOKED
                car.save()

                request.session['booking_id'] = booking.id
                messages.success(request, "Booking submitted successfully!")
                return redirect('home')

        except Exception as e:
            messages.error(request, f"An error occurred: {str(e)}")
            return redirect('car_list')

    return render(request, 'booking_form.html', {'car': car})


    