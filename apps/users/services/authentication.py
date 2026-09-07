from django.contrib.auth import authenticate
from django.contrib.auth.models import User


def validate_registration(email, password, confirm_password):
    if password != confirm_password:
        return "Passwords do not match."

    if User.objects.filter(username=email).exists():
        return "Email already registered."

    return None


def create_user_account(email, password):
    return User.objects.create_user(
        username=email,
        email=email,
        password=password,
    )


def authenticate_user_by_email(request, email, password):
    try:
        username = User.objects.get(email=email).username
    except User.DoesNotExist:
        return None

    return authenticate(request, username=username, password=password)
