from django.urls import path
from .views import booking, booking_list, checkout, booking_step_1,booking_step_2, submit_booking, booking_summary

urlpatterns = [
    path('booking/', booking, name='booking'), 
    path('my-bookings/', booking_list, name='booking_list'), 
    path('checkout/<int:booking_id>/', checkout, name='checkout'),
    path("booking/step-1/", booking_step_1, name="booking_step_1"),
    path("booking/step-2/", booking_step_2, name="booking_step_2"),
    path("booking-summary/", booking_summary, name="booking_summary"),  
    path("booking/submit/<int:car_id>/", submit_booking, name="submit_booking"),
]




