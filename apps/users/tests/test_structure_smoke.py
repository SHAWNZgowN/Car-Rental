from django.test import SimpleTestCase
from django.urls import resolve

from apps.rentals import views as rentals_views
from apps.users import views
from apps.users.views import (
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


class UsersStructureSmokeTests(SimpleTestCase):
    def test_views_package_exports_public_entrypoints(self):
        self.assertIs(views.about, about)
        self.assertIs(
            views.customer_notifications_partial, customer_notifications_partial
        )
        self.assertIs(
            views.delete_read_customer_notifications,
            delete_read_customer_notifications,
        )
        self.assertIs(
            views.mark_all_customer_notifications_read,
            mark_all_customer_notifications_read,
        )
        self.assertIs(
            views.mark_customer_notification_read,
            mark_customer_notification_read,
        )
        self.assertIs(views.profile_view, profile_view)
        self.assertIs(views.register, register)
        self.assertIs(views.signIn, signIn)
        self.assertIs(views.signUp, signUp)
        self.assertIs(views.userLogin, userLogin)

    def test_root_url_resolves_to_public_storefront(self):
        match = resolve("/")
        self.assertIs(match.func, rentals_views.home)

    def test_users_signup_url_resolves_to_users_signup(self):
        match = resolve("/users/")
        self.assertIs(match.func, views.signUp)
