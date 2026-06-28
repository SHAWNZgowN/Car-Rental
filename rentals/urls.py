from django.urls import path
from .views import home, book_car, filter_cars, search_cars, about

urlpatterns = [
    path('home/', home, name='home'), 
    path("book-car/<int:car_id>/", book_car, name="book_car"), 
    path('filter-cars/', filter_cars, name='filter_cars'),
    path('search-cars/', search_cars, name='search_cars'),
    path('about/', about, name='about'),
]

