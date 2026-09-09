"""
Admin Panel Services Package

Business logic modules for admin panel functionality.
"""

from .booking_actions import (
    approve_booking_with_driver_workflow,
    approve_booking_workflow,
    assign_driver_workflow,
    confirm_counter_payment_workflow,
    decline_booking_workflow,
    get_available_drivers_for_booking,
)
from .exports import build_booking_reports_filename, build_booking_reports_workbook
from .notifications import (
    create_customer_notification,
    create_staff_counter_payment_notifications,
    mark_all_staff_notifications_read,
    mark_staff_notification_read,
)
from .pos import (
    build_pos_page_context,
    build_pos_pricing_context,
    create_pos_booking_from_payload,
    get_available_cars_for_range,
    get_available_drivers_for_range,
)
from .receipts import build_booking_receipt_context, build_extension_details_context
from .report_service import (
    build_filter_context,
    build_filter_description,
    get_filtered_bookings_queryset,
    parse_report_filters,
)

__all__ = [
    "approve_booking_with_driver_workflow",
    "approve_booking_workflow",
    "assign_driver_workflow",
    "build_booking_receipt_context",
    "build_booking_reports_filename",
    "build_booking_reports_workbook",
    "build_extension_details_context",
    "build_filter_context",
    "build_filter_description",
    "build_pos_page_context",
    "build_pos_pricing_context",
    "confirm_counter_payment_workflow",
    "create_customer_notification",
    "create_pos_booking_from_payload",
    "create_staff_counter_payment_notifications",
    "decline_booking_workflow",
    "get_available_cars_for_range",
    "get_available_drivers_for_booking",
    "get_available_drivers_for_range",
    "get_filtered_bookings_queryset",
    "mark_all_staff_notifications_read",
    "mark_staff_notification_read",
    "parse_report_filters",
]
