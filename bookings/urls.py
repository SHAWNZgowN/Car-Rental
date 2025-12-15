from django.urls import path
from .views import (
    booking, booking_list, checkout, booking_step_1, booking_step_2, 
    submit_booking, cancel_booking, create_payment_intent, 
    attach_payment_method, payment_success, view_booking_receipt, 
    user_booking_detail_modal, user_declined_booking_modal, request_extension, 
    create_extension_payment_intent, extension_payment_success,
    extension_modal, user_booking_extensions, locate_return,
    get_occupied_dates, paymongo_webhook, get_extension_limit
)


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
    path('declined-booking-modal/<int:pk>/', user_declined_booking_modal, name='user_declined_booking_modal'),
    
    # Booking Extension endpoints
    path('extension/modal/<int:booking_id>/', extension_modal, name='extension_modal'),
    path('extension/history/<int:booking_id>/', user_booking_extensions, name='user_booking_extensions'),
    path('extension/request/<int:booking_id>/', request_extension, name='request_extension'),
    path('extension/create-intent/<int:extension_id>/', create_extension_payment_intent, name='create_extension_payment_intent'),
    path('extension/payment-success/', extension_payment_success, name='extension_payment_success'),
    path('locate-return/<int:booking_id>/', locate_return, name='locate_return'),
    
    # API endpoints
    path('api/occupied-dates/<int:car_id>/', get_occupied_dates, name='get_occupied_dates'),
    path('api/extension-limit/<int:booking_id>/', get_extension_limit, name='get_extension_limit'),
    
    # Webhook endpoints
    path('webhooks/paymongo/', paymongo_webhook, name='paymongo_webhook'),
]

