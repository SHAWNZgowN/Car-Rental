"""
Admin Panel Authentication Views

Handles staff login and authentication.
"""

from django.contrib.auth import authenticate, login
from django.contrib.auth.models import User
from django.shortcuts import redirect, render

from apps.admin_panel.permissions import in_staff_group
from config.utils.messages import add_message


def adminLogin(request):
    """Render the admin login page."""
    return render(request, "admin_panel/adminLogin.html")


def staff_login(request):
    """Handle staff login POST request."""
    if request.method == "POST":
        email = request.POST.get("email", "").strip()
        password = request.POST.get("password", "")

        if not email or not password:
            add_message(request, "Please enter both email and password.", level="error")
            return render(request, "admin_panel/adminLogin.html")

        # Find user by email (case-insensitive)
        qs = User.objects.filter(email__iexact=email)
        if not qs.exists():
            add_message(request, "Invalid email or password.", level="error")
            return render(request, "admin_panel/adminLogin.html")

        # If multiple users share the same email, block and ask to fix
        if qs.count() > 1:
            add_message(
                request,
                "Multiple accounts use this email. Contact admin.",
                level="error",
            )
            return render(request, "admin_panel/adminLogin.html")

        user = qs.first()
        user_auth = authenticate(request, username=user.username, password=password)
        if user_auth is None:
            add_message(request, "Invalid email or password.", level="error")
            return render(request, "admin_panel/adminLogin.html")

        if not in_staff_group(user_auth):
            add_message(request, "You do not have Staff access.", level="error")
            return render(request, "admin_panel/adminLogin.html")

        # All good
        login(request, user_auth)
        return redirect("adminReport")

    # GET
    return render(request, "admin_panel/adminLogin.html")
