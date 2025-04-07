from django.contrib.auth.decorators import login_required
from django.shortcuts import render, get_object_or_404
from .models import Car

@login_required
def home(request):
    cars = Car.objects.filter(status=Car.Status.AVAILABLE)  # Retrieve only available cars
    return render(request, "rentals/home.html", {"cars": cars})

def book_car(request, car_id):
    """
    Stores selected car details in session and renders the booking page.
    """
    car = get_object_or_404(Car, id=car_id)

    # Store car details in session
    request.session["selected_car"] = {
        "id": car.id,
        "name": car.name,
        "brand": car.get_brand_display(),
        "fuel_type": car.get_fuel_type_display(),
        "transmission": car.get_transmission_display(),
        "category": car.get_category_display(),
        "mileage": car.mileage,
        "seats": car.seats,
        "price": str(car.price), 
        "image_url": car.image.url if car.image else "",
    }

    request.session.modified = True

    return render(request, "bookings/bookings.html", {"car": car})

