from datetime import date
from io import BytesIO

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_spreadsheet_cell(value):
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return f"'{value}"
    return value


def build_booking_reports_workbook(bookings):
    wb = Workbook()
    ws = wb.active
    ws.title = "Booking Reports"

    headers = [
        "Customer",
        "Car",
        "Grand Total",
        "Penalty",
        "Status",
        "Action Date",
    ]
    ws.append(headers)

    header_fill = PatternFill(
        start_color="1E40AF", end_color="1E40AF", fill_type="solid"
    )
    header_font = Font(color="FFFFFF", bold=True, size=11)
    border = Border(
        left=Side(style="thin", color="D1D5DB"),
        right=Side(style="thin", color="D1D5DB"),
        top=Side(style="thin", color="D1D5DB"),
        bottom=Side(style="thin", color="D1D5DB"),
    )

    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border

    ws.freeze_panes = "A2"

    for index, booking in enumerate(bookings, start=2):
        customer_name = booking.guest_name
        if booking.user:
            customer_name = booking.user.get_full_name() or booking.user.username
        penalty_amt = float(booking.penalty_total) if booking.penalty_total else 0.00

        ws.append(
            [
                sanitize_spreadsheet_cell(customer_name),
                sanitize_spreadsheet_cell(booking.car.name),
                float(booking.grand_total),
                penalty_amt,
                booking.get_status_display(),
                timezone.localtime(booking.get_action_date()).strftime(
                    "%Y-%m-%d %I:%M %p"
                ),
            ]
        )

        row_fill = PatternFill(
            start_color="F9FAFB" if index % 2 == 0 else "FFFFFF",
            end_color="F9FAFB" if index % 2 == 0 else "FFFFFF",
            fill_type="solid",
        )
        for cell in ws[index]:
            cell.fill = row_fill
            cell.border = border
            cell.alignment = Alignment(vertical="center")

    for row in ws.iter_rows(min_row=2, min_col=3, max_col=4):
        for cell in row:
            cell.number_format = "₱#,##0.00"
            cell.alignment = Alignment(horizontal="right", vertical="center")

    for row in ws.iter_rows(min_row=2, min_col=6, max_col=6):
        for cell in row:
            cell.alignment = Alignment(horizontal="center", vertical="center")

    for column, width in {"A": 25, "B": 30, "C": 15, "D": 15, "E": 12, "F": 20}.items():
        ws.column_dimensions[column].width = width

    ws.auto_filter.ref = ws.dimensions

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio.getvalue()


def build_booking_reports_filename(filters):
    start_date = filters.get("start_date")
    end_date = filters.get("end_date")

    if start_date and end_date:
        return (
            f"booking_reports_{start_date.isoformat()}_to_{end_date.isoformat()}.xlsx"
        )
    if start_date:
        return f"booking_reports_from_{start_date.isoformat()}.xlsx"
    if end_date:
        return f"booking_reports_until_{end_date.isoformat()}.xlsx"
    return f"booking_reports_{date.today().isoformat()}.xlsx"
