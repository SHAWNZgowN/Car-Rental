from django.urls import path
from .views import home, book_car
from django.contrib.auth.views import LogoutView

urlpatterns = [
    path('home/', home, name='home'), 
    path('users/logout/', LogoutView.as_view(next_page='/users/login/'), name='logout'),
    path("book-car/<int:car_id>/", book_car, name="book_car"), 
]

