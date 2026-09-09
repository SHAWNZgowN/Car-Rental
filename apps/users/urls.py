from django.urls import path

from .views import (
    about,
    customer_notifications_partial,
    delete_read_customer_notifications,
    mark_all_customer_notifications_read,
    mark_customer_notification_read,
    profile_view,
    register,
    signIn,
    signUp,
    userLogin,
)

urlpatterns = [
    path("", signUp, name="signup"),
    path("login/", userLogin, name="login"),
    path("register/", register, name="register"),
    path("signin/", signIn, name="signin"),
    path("about/", about, name="about"),
    path("profile/", profile_view, name="profile"),
    # Customer Notification HTMX Endpoints
    path(
        "notifications/partial/",
        customer_notifications_partial,
        name="customer_notifications_partial",
    ),
    path(
        "notifications/<int:notification_id>/read/",
        mark_customer_notification_read,
        name="mark_customer_notification_read",
    ),
    path(
        "notifications/mark-all-read/",
        mark_all_customer_notifications_read,
        name="mark_all_customer_notifications_read",
    ),
    path(
        "notifications/remove-read/",
        delete_read_customer_notifications,
        name="delete_read_customer_notifications",
    ),
]
