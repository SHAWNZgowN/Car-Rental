"""
Admin Panel Authentication Views

Handles staff login and authentication.
"""

from django.contrib.auth import authenticate, login
from django.contrib.auth.models import User
from django.http import HttpResponse
from django.shortcuts import redirect, render

from apps.admin_panel.permissions import in_staff_group
from config.utils.messages import add_message
from config.utils.rate_limit import is_rate_limited

INVALID_CREDENTIALS_MSG = "Invalid email or password."


def adminLogin(request):
    """Render the admin login page."""
    return render(request, "admin_panel/adminLogin.html")


def staff_login(request):
    """Handle staff login POST request."""
    if request.method == "POST":
        email = request.POST.get("email", "").strip()
        password = request.POST.get("password", "")

        if is_rate_limited(request, "staff_login", email):
            return HttpResponse(
                "Too many attempts. Please try again later.", status=429
            )

        if not email or not password:
            add_message(request, "Please enter both email and password.", level="error")
            return render(request, "admin_panel/adminLogin.html")

        qs = User.objects.filter(email__iexact=email)
        if qs.count() != 1:
            add_message(request, INVALID_CREDENTIALS_MSG, level="error")
            return render(request, "admin_panel/adminLogin.html")

        user = qs.first()
        user_auth = authenticate(request, username=user.username, password=password)
        if user_auth is None or not in_staff_group(user_auth):
            add_message(request, INVALID_CREDENTIALS_MSG, level="error")
            return render(request, "admin_panel/adminLogin.html")

        login(request, user_auth)
        return redirect("adminReport")

    return render(request, "admin_panel/adminLogin.html")
