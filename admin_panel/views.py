from django.shortcuts import render
from io import BytesIO
from django.http import HttpResponse, JsonResponse
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from django.contrib import messages
from django.db.models import Sum, Count
from datetime import date
from bookings.models import Booking
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from django.shortcuts import render, redirect
from django.db.models.functions import ExtractMonth, ExtractYear

# Create your views here.
def adminLogin(request):
    return render(request, 'admin_panel/adminLogin.html')

def in_staff_group(user):
    return user.is_authenticated and user.groups.filter(name='Staff').exists()

def staff_login(request):
    if request.method == 'POST':
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '')

        if not email or not password:
            messages.error(request, "Please enter both email and password.")
            return render(request, 'admin_panel/adminLogin.html')

        # Find user by email (case-insensitive)
        qs = User.objects.filter(email__iexact=email)
        if not qs.exists():
            messages.error(request, "Invalid email or password.")
            return render(request, 'admin_panel/adminLogin.html')

        # If multiple users share the same email, block and ask to fix
        if qs.count() > 1:
            messages.error(request, "Multiple accounts use this email. Contact admin.")
            return render(request, 'admin_panel/adminLogin.html')

        user = qs.first()
        user_auth = authenticate(request, username=user.username, password=password)
        if user_auth is None:
            messages.error(request, "Invalid email or password.")
            return render(request, 'admin_panel/adminLogin.html')

        if not in_staff_group(user_auth):
            messages.error(request, "You do not have Staff access.")
            return render(request, 'admin_panel/adminLogin.html')

        # All good
        login(request, user_auth)
        return redirect('adminReport')

    # GET
    return render(request, 'admin_panel/adminLogin.html')

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def adminReport(request):
    # Stats
    current_year = date.today().year
    current_month = date.today().month

    total_sales_year = Booking.objects.filter(
        created_at__year=current_year,
        status__in=['paid', 'completed']
    ).aggregate(total=Sum('grand_total'))['total'] or 0

    total_sales_month = Booking.objects.filter(
        created_at__year=current_year,
        created_at__month=current_month,
        status__in=['paid', 'completed']
    ).aggregate(total=Sum('grand_total'))['total'] or 0

    total_bookings = Booking.objects.filter(status="Pending").count()

    # Report table bookings
    bookings = Booking.objects.select_related("user", "car").order_by("-created_at")

    context = {
        "total_sales_year": total_sales_year,
        "total_sales_month": total_sales_month,
        "total_bookings": total_bookings,
        "bookings": bookings,
    }
    return render(request, "admin_panel/adminReport.html", context)

def _payment_status_safe(b):
    # Booking has related_name='payment' on Payment OneToOneField
    p = getattr(b, "payment", None)
    return getattr(p, "status", "")

@login_required  # (Optional) add your StaffRole guard here if needed
def export_bookings_xlsx(request):
    qs = (
        Booking.objects
        .select_related("user", "car")
        .order_by("-created_at")
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Bookings"

    headers = [
        "Booking ID", "Customer", "Car",
        "Pickup", "Return", "Days",
        "Payment Method", "Daily Rate",
        "Total Price", "Convenience Fee", "Grand Total",
        "Booking Status", "Payment Status", "Created At"
    ]
    ws.append(headers)

    for b in qs:
        ws.append([
            b.id,
            b.user.username,
            b.car.name,
            f"{b.pickup_date} {b.pickup_time}",
            f"{b.return_date} {b.return_time}",
            b.number_of_days,
            b.payment_method,
            float(b.daily_rate),
            float(b.total_price),
            float(b.convenience_fee),
            float(b.grand_total),
            b.status,
            _payment_status_safe(b),
            b.created_at.strftime("%Y-%m-%d %H:%M"),
        ])

    # Format currency columns (8..11 = Daily Rate..Grand Total)
    for row in ws.iter_rows(min_row=2, min_col=8, max_col=11):
        for cell in row:
            cell.number_format = '#,##0.00'  # or '[$-en-PH]₱ #,##0.00'

    # Auto column widths
    for column_cells in ws.columns:
        length = max(len(str(c.value)) if c.value is not None else 0 for c in column_cells)
        ws.column_dimensions[get_column_letter(column_cells[0].column)].width = min(length + 2, 40)

    # Stream to response
    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    filename = f"admin_reports_{date.today().isoformat()}.xlsx"
    resp = HttpResponse(
        bio.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp

def revenue_data(request):
    # --- Monthly ---
    monthly_qs = (
        Booking.objects
        .filter(status__in=["paid", "completed"])
        .annotate(month=ExtractMonth("created_at"))
        .values("month")
        .annotate(total=Sum("grand_total"))
        .order_by("month")
    )
    monthly_data = [0] * 12
    for m in monthly_qs:
        monthly_data[m["month"] - 1] = float(m["total"])

    # --- Yearly ---
    yearly_qs = (
        Booking.objects
        .filter(status__in=["paid", "completed"])
        .annotate(year=ExtractYear("created_at"))
        .values("year")
        .annotate(total=Sum("grand_total"))
        .order_by("year")
    )
    yearly_data = [{"year": y["year"], "total": float(y["total"])} for y in yearly_qs]

    return JsonResponse({
        "monthly": monthly_data,
        "yearly": yearly_data,
    })

def revenue_panel(request):
    return render(request, "admin_panel/partials/_revenue_panel.html")

def reports_panel(request):
    bookings = Booking.objects.all()
    return render(request, "admin_panel/partials/_reports_panel.html", {"bookings": bookings})

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def adminCars(request):
    return render(request, 'admin_panel/adminCars.html')

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def adminBookings(request):
    return render(request, 'admin_panel/adminBookings.html')

