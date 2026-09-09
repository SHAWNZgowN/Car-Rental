from django.contrib.auth import login, logout
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.users.services.authentication import (
    authenticate_user_by_email,
    create_user_account,
    validate_registration,
)
from config.utils.messages import add_message


def about(request):
    return render(request, "users/aboutUs.html")


def signUp(request):
    return render(request, "users/signup.html")


def userLogin(request):
    return render(request, "users/userLogIn.html")


@require_POST
def logout_user(request):
    """Logs out the current user and redirects to the login page.

    Handles logout via POST only to protect against CSRF-based forced logouts.
    This overrides allauth's /accounts/logout/ which requires a confirmation
    page template (account/logout.html) that we do not provide.
    """
    logout(request)
    return redirect("login")


def register(request):
    if request.method == "POST":
        email = request.POST.get("email")
        password = request.POST.get("password")
        confirm_password = request.POST.get("confirm_password")

        error_message = validate_registration(email, password, confirm_password)
        if error_message:
            add_message(request, error_message, level="error")
            return redirect("signup")

        create_user_account(email, password)
        add_message(
            request,
            "Account created successfully! You can now log in.",
            level="success",
        )
        return redirect("login")

    return render(request, "users/register.html")


def signIn(request):
    if request.method == "POST":
        email = request.POST.get("email")
        password = request.POST.get("password")

        user = authenticate_user_by_email(request, email, password)
        if user is not None:
            login(request, user)
            return redirect("home")

        add_message(request, "Invalid email or password.", level="error")
        return redirect("login")

    return render(request, "users/login.html")
