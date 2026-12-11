import csv

from django.contrib import admin
from django.http import HttpResponse

from apps.admin_panel.services.exports import sanitize_spreadsheet_cell

DEFAULT_ACTIONS = [
    "approve_bookings",
    "mark_as_completed",
    "cancel_bookings",
    "export_selected",
]

STATUS_STYLES = {
    "pending": ("#f59e0b", "⏳"),
    "approved": ("#3b82f6", "✓"),
    "paid": ("#10b981", "💰"),
    "completed": ("#059669", "✅"),
    "canceled": ("#6b7280", "✕"),
    "declined": ("#ef4444", "✕"),
    "penalty": ("#dc2626", "⚠️"),
    "unpaid": ("#f97316", ""),
}


@admin.action(description="Approve selected bookings", permissions=["change"])
def approve_bookings(modeladmin, request, queryset):
    count = queryset.filter(status="pending").update(status="approved")
    modeladmin.message_user(request, f"{count} booking(s) approved.")


@admin.action(description="Mark as completed", permissions=["change"])
def mark_as_completed(modeladmin, request, queryset):
    count = queryset.filter(status="paid").update(status="completed")
    modeladmin.message_user(request, f"{count} booking(s) marked as completed.")


@admin.action(description="Cancel selected bookings", permissions=["change"])
def cancel_bookings(modeladmin, request, queryset):
    count = queryset.exclude(status__in=["completed", "canceled"]).update(
        status="canceled"
    )
    modeladmin.message_user(request, f"{count} booking(s) canceled.")


@admin.action(description="Export selected bookings to CSV")
def export_selected(modeladmin, request, queryset):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="bookings.csv"'
    writer = csv.writer(response)
    writer.writerow(
        ["ID", "Customer", "Car", "Pickup Date", "Return Date", "Status", "Grand Total"]
    )
    for obj in queryset.select_related("car", "user"):
        customer = obj.customer_display_name
        writer.writerow(
            [
                obj.id,
                sanitize_spreadsheet_cell(customer),
                sanitize_spreadsheet_cell(str(obj.car)),
                obj.pickup_date,
                obj.return_date,
                obj.status,
                obj.grand_total,
            ]
        )
    return response
