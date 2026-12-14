from datetime import date
from io import BytesIO

from django.utils import timezone

from config.utils.sanitizers import sanitize_spreadsheet_cell


def build_booking_reports_workbook(bookings):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook(write_only=True)
    ws = wb.create_sheet(title="Booking Reports")

    for column, width in {"A": 25, "B": 30, "C": 15, "D": 15, "E": 12, "F": 20}.items():
        ws.column_dimensions[column].width = width
    ws.freeze_panes = "A2"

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
    center_align = Alignment(horizontal="center", vertical="center")
    right_align = Alignment(horizontal="right", vertical="center")
    left_align = Alignment(vertical="center")
    even_fill = PatternFill(start_color="F9FAFB", end_color="F9FAFB", fill_type="solid")
    odd_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")

    headers = [
        "Customer",
        "Car",
        "Grand Total",
        "Penalty",
        "Status",
        "Action Date",
    ]
    header_cells = []
    for title in headers:
        cell = WriteOnlyCell(ws, value=title)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_align
        cell.border = border
        header_cells.append(cell)
    ws.append(header_cells)

    if hasattr(bookings, "prefetch_related") and hasattr(bookings, "iterator"):
        row_iter = bookings.prefetch_related(None).iterator(chunk_size=500)
    else:
        row_iter = bookings

    for index, booking in enumerate(row_iter, start=2):
        customer_name = booking.guest_name
        if booking.user:
            customer_name = booking.user.get_full_name() or booking.user.username
        penalty_amt = float(booking.penalty_total) if booking.penalty_total else 0.00
        row_fill = even_fill if index % 2 == 0 else odd_fill

        values = [
            sanitize_spreadsheet_cell(customer_name),
            sanitize_spreadsheet_cell(booking.car.name),
            float(booking.grand_total),
            penalty_amt,
            booking.get_status_display(),
            timezone.localtime(booking.get_action_date()).strftime("%Y-%m-%d %I:%M %p"),
        ]
        row_cells = []
        for col_idx, val in enumerate(values, start=1):
            cell = WriteOnlyCell(ws, value=val)
            cell.fill = row_fill
            cell.border = border
            if col_idx in (3, 4):
                cell.number_format = "₱#,##0.00"
                cell.alignment = right_align
            elif col_idx == 6:
                cell.alignment = center_align
            else:
                cell.alignment = left_align
            row_cells.append(cell)
        ws.append(row_cells)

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
