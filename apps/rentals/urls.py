from django.urls import path

from .views import (
    about,
    book_car,
    filter_cars,
    home,
    search_cars,
    serve_driver_license,
)

urlpatterns = [
    path("home/", home, name="home"),
    path("book-car/<int:car_id>/", book_car, name="book_car"),
    path("filter-cars/", filter_cars, name="filter_cars"),
    path("search-cars/", search_cars, name="search_cars"),
    path("about/", about, name="rentals_about_legacy"),
    path(
        "drivers/<int:driver_id>/license/<str:field_name>/",
        serve_driver_license,
        name="driver_license_document",
    ),
]
