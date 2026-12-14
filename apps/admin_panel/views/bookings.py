"""
Admin Panel Booking Management Views

Handles booking list, modals, and filtering.
"""

from datetime import date

from django.conf import settings
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.utils.decorators import method_decorator
from django.views import View

from apps.admin_panel.filters import AdminBookingFilter
from apps.admin_panel.permissions import in_staff_group
from apps.bookings.helpers import check_and_cancel_expired_bookings_throttled
from apps.bookings.models import Booking
from config.utils.sanitizers import normalize_facebook_url

staff_required = [
    login_required(login_url="staff_login"),
    user_passes_test(in_staff_group, login_url="staff_login"),
]


@method_decorator(staff_required, name="dispatch")
class AdminBookingsView(View):
    """
    Renders the main booking management shell with tabs.
    The content for each tab is loaded dynamically via HTMX.
    """

    def get(self, request):
        return render(request, "admin_panel/adminBookings.html")


@method_decorator(staff_required, name="dispatch")
class BookingListPartialView(View):
    """
    HTMX view to fetch filtered and paginated booking list by tab.
    Optimized with select_related for car_instance and extension annotations.
    """

    def get(self, request, tab):
        if tab == "bookings":
            check_and_cancel_expired_bookings_throttled()

        if tab == "accounts":
            users_qs = (
                User.objects.filter(profile__isnull=False)
                .select_related("profile")
                .order_by("username")
            )
            page_obj = Paginator(users_qs, 25).get_page(request.GET.get("page"))
            return render(
                request,
                "admin_panel/partials/_booking_accounts_tab.html",
                {"users": page_obj, "page_obj": page_obj},
            )

        context = {
            "current_tab": tab,
            "BOOKING_EXPIRY_SECONDS": getattr(settings, "BOOKING_EXPIRY_SECONDS", 60),
        }

        today = date.today()
        base_queryset = Booking.objects.for_admin()

        (
            queryset,
            available_filters,
            selected_filters,
            order_by,
        ) = AdminBookingFilter.filter_tab(base_queryset, tab, request.GET, today)

        context["available_filters"] = available_filters
        context["selected_filters"] = selected_filters

        paginator = Paginator(queryset.order_by(*order_by), 10)
        page_number = request.GET.get("page")
        page_obj = paginator.get_page(page_number)
        context["bookings"] = page_obj

        if page_number and page_obj.number > 1:
            return render(
                request, "admin_panel/partials/_booking_card_list.html", context
            )

        return render(
            request, "admin_panel/partials/_booking_management_panel.html", context
        )


@method_decorator(staff_required, name="dispatch")
class BookingDetailModalView(View):
    """Display booking details in modal with all related data optimized."""

    def get(self, request, pk):
        booking = get_object_or_404(Booking.objects.for_admin_detail(), pk=pk)
        return render(
            request,
            "admin_panel/partials/_booking_detail_modal.html",
            {
                "booking": booking,
                "guest_facebook_url": normalize_facebook_url(booking.guest_facebook),
            },
        )


# Function wrappers for backwards compatibility and smoke test resolution
adminBookings = AdminBookingsView.as_view()
adminBookings.__name__ = "adminBookings"

booking_list_partial = BookingListPartialView.as_view()
booking_list_partial.__name__ = "booking_list_partial"

booking_detail_modal = BookingDetailModalView.as_view()
booking_detail_modal.__name__ = "booking_detail_modal"
