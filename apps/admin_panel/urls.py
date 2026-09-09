from django.urls import path

from . import views

urlpatterns = [
    # --- Authentication & General Admin ---
    path("", views.adminLogin, name="adminLogin"),
    path("staff/login/", views.staff_login, name="staff_login"),
    path("adminReport/", views.adminReport, name="adminReport"),
    path(
        "adminReport/export/xlsx/",
        views.export_bookings_xlsx,
        name="export_bookings_xlsx",
    ),
    path(
        "booking-receipt-modal/<int:pk>/",
        views.booking_receipt_modal,
        name="booking_receipt_modal",
    ),
    # --- Car Management ---
    path("adminCars/", views.adminCars, name="adminCars"),
    path("cars/list/<str:status>/", views.car_list_partial, name="car_list_partial"),
    path(
        "cars/<int:car_id>/instances/",
        views.car_instances_list,
        name="car_instances_list",
    ),
    path(
        "cars/<int:pk>/change-status/",
        views.change_car_status,
        name="change_car_status",
    ),
    path(
        "cars/<int:car_id>/change-instance-status/",
        views.change_instance_status,
        name="change_instance_status",
    ),
    # ===================================================================
    # === REFACTORED BOOKING MANAGEMENT URLS ============================
    # ===================================================================
    # Main entry point for the booking management page
    path("adminBookings/", views.adminBookings, name="adminBookings"),
    # URL for fetching MAIN tab content (uses the 'router' view)
    path(
        "adminBookings/list/<str:tab>/",
        views.booking_list_partial,
        name="booking_list_partial",
    ),
    # NEW: HTMX partial for fetching modal content (replaces detail)
    path(
        "adminBookings/modal/<int:pk>/",
        views.booking_detail_modal,
        name="booking_detail_modal",
    ),
    # Action URLs (these are kept, but point to the refactored views)
    path(
        "adminBookings/<int:pk>/approve/", views.approve_booking, name="approve_booking"
    ),
    path(
        "adminBookings/<int:pk>/decline/", views.decline_booking, name="decline_booking"
    ),
    path(
        "adminBookings/<int:pk>/decline-reason/",
        views.decline_reason_modal,
        name="decline_reason_modal",
    ),
    path(
        "adminBookings/<int:pk>/start-rental/", views.start_rental, name="start_rental"
    ),
    path(
        "adminBookings/<int:pk>/complete-rental/",
        views.complete_rental,
        name="complete_rental",
    ),
    path(
        "bookings/<int:pk>/complete/",
        views.complete_booking_and_maintenance,
        name="complete_booking_and_maintenance",
    ),
    # === COUNTER PAYMENT FEATURE URL ===
    path(
        "adminBookings/<int:pk>/confirm-counter-payment/",
        views.confirm_counter_payment,
        name="confirm_counter_payment",
    ),
    # === DRIVER ASSIGNMENT FEATURE URLS ===
    path(
        "adminBookings/<int:pk>/assign-driver-modal/",
        views.assign_driver_modal,
        name="assign_driver_modal",
    ),
    path(
        "adminBookings/<int:pk>/assign-driver/",
        views.assign_driver,
        name="assign_driver",
    ),
    path(
        "adminBookings/<int:pk>/approve-with-driver/",
        views.approve_booking_with_driver,
        name="approve_booking_with_driver",
    ),
    # === PENALTY FEATURE URLS ===
    path(
        "bookings/<int:booking_pk>/penalty-modal/",
        views.penalty_modal,
        name="penalty_modal",
    ),
    path(
        "bookings/<int:booking_pk>/add-penalty/", views.add_penalty, name="add_penalty"
    ),
    path(
        "bookings/<int:booking_pk>/mark-penalty-paid/",
        views.mark_penalty_paid,
        name="mark_penalty_paid",
    ),
    path(
        "bookings/<int:booking_pk>/mark-delinquent/",
        views.mark_delinquent,
        name="mark_delinquent",
    ),
    # === BOOKING EXTENSION FEATURE URLS ===
    path(
        "adminBookings/<int:booking_id>/extensions/",
        views.view_booking_extensions,
        name="view_booking_extensions",
    ),
    path(
        "adminBookings/<int:booking_id>/receipt/",
        views.admin_view_receipt,
        name="admin_view_receipt",
    ),
    # ===================================================================
    # --- Helper & Other Unrelated URLs ---
    path("revenue_data/", views.revenue_data, name="revenue_data"),
    path("revenue_panel/", views.revenue_panel, name="revenue_panel"),
    path("reports_panel/", views.reports_panel, name="reports_panel"),
    path("print-report/", views.print_report_view, name="print_report"),
    # === POS / CASHIER FEATURE URLS ===
    path("pos/", views.adminPOS, name="adminPOS"),
    path("pos/cars/", views.pos_available_cars, name="pos_available_cars"),
    path("pos/calculate/", views.pos_calculate_price, name="pos_calculate_price"),
    path("pos/create/", views.pos_create_booking, name="pos_create_booking"),
    path("pos/drivers/", views.pos_get_drivers, name="pos_get_drivers"),
    # --- Operations Calendar URLs ---
    path("calendar_panel/", views.calendar_panel, name="calendar_panel"),
    path("calendar_events/", views.calendar_events, name="calendar_events"),
    path("htmx-messages/", views.htmx_messages, name="htmx_messages"),
    # Notification Management URLs
    path(
        "notifications/read/<int:notification_id>/",
        views.mark_notification_read,
        name="mark_notification_read",
    ),
    path(
        "notifications/read/all/",
        views.mark_all_notifications_read,
        name="mark_all_notifications_read",
    ),
    # Confirmation Modal
    path("confirmation-modal/", views.confirmation_modal, name="confirmation_modal"),
]
