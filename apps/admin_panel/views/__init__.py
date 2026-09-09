"""
Admin Panel Views Package

Re-exports all view functions for backward compatibility with urls.py.
The original views.py has been refactored into modular files for better
maintainability and DRY principle adherence.
"""

# Auth views
# Import in_staff_group from permissions for backward compatibility
from apps.admin_panel.permissions import in_staff_group

from .auth import (
    adminLogin,
    staff_login,
)

# Booking action views
from .booking_actions import (
    ApproveBookingView,
    ApproveBookingWithDriverView,
    AssignDriverModalView,
    AssignDriverView,
    ConfirmCounterPaymentView,
    DeclineBookingView,
    DeclineReasonModalView,
    approve_booking,
    approve_booking_with_driver,
    assign_driver,
    assign_driver_modal,
    confirm_counter_payment,
    decline_booking,
    decline_reason_modal,
)

# Booking management views
from .bookings import (
    AdminBookingsView,
    BookingDetailModalView,
    BookingListPartialView,
    adminBookings,
    booking_detail_modal,
    booking_list_partial,
)

# Calendar views
from .calendar import (
    calendar_events,
    calendar_panel,
)

# Car management views
from .cars import (
    adminCars,
    car_instances_list,
    car_list_partial,
    change_car_status,
    change_instance_status,
)

# Export views
from .export import (
    booking_receipt_modal,
    export_bookings_xlsx,
)

# Extension views
from .extensions import (
    admin_view_receipt,
    view_booking_extensions,
)

# Notification views
from .notifications import (
    confirmation_modal,
    htmx_messages,
    mark_all_notifications_read,
    mark_notification_read,
)

# Penalty views
from .penalties import (
    add_penalty,
    mark_delinquent,
    mark_penalty_paid,
    penalty_modal,
)

# POS Views
from .pos import (
    adminPOS,
    pos_available_cars,
    pos_calculate_price,
    pos_create_booking,
    pos_get_drivers,
)

# Rental views
from .rentals import (
    complete_booking_and_maintenance,
    complete_rental,
    start_rental,
)

# Reports views
from .reports import (
    _payment_status_safe,
    adminReport,
    print_report_view,
    reports_panel,
    revenue_data,
    revenue_panel,
)

# All exported views for `from apps.admin_panel.views import *`
__all__ = [
    # Auth
    "adminLogin",
    "staff_login",
    "in_staff_group",
    # Reports
    "adminReport",
    "revenue_data",
    "revenue_panel",
    "reports_panel",
    "print_report_view",
    "_payment_status_safe",
    # Export
    "export_bookings_xlsx",
    "booking_receipt_modal",
    # Calendar
    "calendar_panel",
    "calendar_events",
    # Cars
    "adminCars",
    "car_list_partial",
    "car_instances_list",
    "change_car_status",
    "change_instance_status",
    # Bookings
    "AdminBookingsView",
    "BookingListPartialView",
    "BookingDetailModalView",
    "adminBookings",
    "booking_list_partial",
    "booking_detail_modal",
    # Booking Actions
    "ApproveBookingView",
    "ApproveBookingWithDriverView",
    "AssignDriverModalView",
    "AssignDriverView",
    "ConfirmCounterPaymentView",
    "DeclineBookingView",
    "DeclineReasonModalView",
    "approve_booking",
    "assign_driver_modal",
    "assign_driver",
    "approve_booking_with_driver",
    "decline_booking",
    "decline_reason_modal",
    "confirm_counter_payment",
    # POS Views
    "adminPOS",
    "pos_available_cars",
    "pos_calculate_price",
    "pos_create_booking",
    "pos_get_drivers",
    # Rentals
    "start_rental",
    "complete_rental",
    "complete_booking_and_maintenance",
    # Penalties
    "penalty_modal",
    "add_penalty",
    "mark_penalty_paid",
    "mark_delinquent",
    # Extensions
    "view_booking_extensions",
    "admin_view_receipt",
    # Notifications
    "mark_notification_read",
    "mark_all_notifications_read",
    "htmx_messages",
    "confirmation_modal",
]
