from django.urls import path
from .views import booking, booking_list, checkout, booking_step_1,booking_step_2, submit_booking, cancel_booking, create_payment_intent, attach_payment_method, payment_success, view_booking_receipt, user_booking_detail_modal

urlpatterns = [
    path('booking/', booking, name='booking'), 
    path('my-bookings/', booking_list, name='booking_list'), 
    path('checkout/<int:booking_id>/', checkout, name='checkout'),
    path("booking/step-1/<int:car_id>/", booking_step_1, name="booking_step_1"),
    path("booking/step-2/", booking_step_2, name="booking_step_2"),
    # path("booking-summary/", booking_summary, name="booking_summary"),  
    path("booking/submit/<int:car_id>/", submit_booking, name="submit_booking"),
    path('cancel/<int:booking_id>/', cancel_booking, name='cancel_booking'),
    path('create-payment-intent/<int:booking_id>/', create_payment_intent, name='create_payment_intent'),
    path('attach-payment-method/', attach_payment_method, name='attach_payment_method'),
    path('payment/confirmation/', payment_success, name='payment_confirmation'),
    path('receipt/<int:booking_id>/', view_booking_receipt, name='view_receipt'),
    path('booking-detail-modal/<int:booking_id>/', user_booking_detail_modal, name='user_booking_detail_modal'),
]
