from django.urls import path

from .views import (
    attach_payment_method,
    booking,
    booking_list,
    booking_step_1,
    booking_step_2,
    cancel_booking,
    checkout,
    create_extension_payment_intent,
    create_payment_intent,
    extension_modal,
    extension_payment_success,
    get_extension_limit,
    get_occupied_dates,
    locate_return,
    payment_success,
    paymongo_webhook,
    request_extension,
    submit_booking,
    user_booking_detail_modal,
    user_booking_extensions,
    user_declined_booking_modal,
    view_booking_receipt,
)

urlpatterns = [
    path("booking/", booking, name="booking"),
    path("my-bookings/", booking_list, name="booking_list"),
    path("checkout/<int:booking_id>/", checkout, name="checkout"),
    path("booking/step-1/<int:car_id>/", booking_step_1, name="booking_step_1"),
    path("booking/step-2/", booking_step_2, name="booking_step_2"),
    # path("booking-summary/", booking_summary, name="booking_summary"),
    path("booking/submit/<int:car_id>/", submit_booking, name="submit_booking"),
    path("cancel/<int:booking_id>/", cancel_booking, name="cancel_booking"),
    path(
        "create-payment-intent/<int:booking_id>/",
        create_payment_intent,
        name="create_payment_intent",
    ),
    path("attach-payment-method/", attach_payment_method, name="attach_payment_method"),
    path("payment/confirmation/", payment_success, name="payment_confirmation"),
    path("receipt/<int:booking_id>/", view_booking_receipt, name="view_receipt"),
    path(
        "booking-detail-modal/<int:booking_id>/",
        user_booking_detail_modal,
        name="user_booking_detail_modal",
    ),
    path(
        "declined-booking-modal/<int:pk>/",
        user_declined_booking_modal,
        name="user_declined_booking_modal",
    ),
    # Booking Extension endpoints
    path("extension/modal/<int:booking_id>/", extension_modal, name="extension_modal"),
    path(
        "extension/history/<int:booking_id>/",
        user_booking_extensions,
        name="user_booking_extensions",
    ),
    path(
        "extension/request/<int:booking_id>/",
        request_extension,
        name="request_extension",
    ),
    path(
        "extension/create-intent/<int:extension_id>/",
        create_extension_payment_intent,
        name="create_extension_payment_intent",
    ),
    path(
        "extension/payment-success/",
        extension_payment_success,
        name="extension_payment_success",
    ),
    path("locate-return/<int:booking_id>/", locate_return, name="locate_return"),
    # API endpoints
    path(
        "api/occupied-dates/<int:car_id>/",
        get_occupied_dates,
        name="get_occupied_dates",
    ),
    path(
        "api/extension-limit/<int:booking_id>/",
        get_extension_limit,
        name="get_extension_limit",
    ),
    # Webhook endpoints
    path("webhooks/paymongo/", paymongo_webhook, name="paymongo_webhook"),
]
