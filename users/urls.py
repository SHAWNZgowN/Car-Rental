from django.urls import path
from .views import signup_view  # Import the view

urlpatterns = [
    path("signup/", signup_view, name="signup"),  # URL for signup page
]
