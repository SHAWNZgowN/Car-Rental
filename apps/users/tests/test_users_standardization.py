from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from rest_framework.test import APIRequestFactory

from apps.admin_panel.models import Notification
from apps.users.filters import (
    ProfileFilter,
    apply_profile_filters,
    apply_user_filters,
)
from apps.users.models import Profile, ProfileQuerySet
from apps.users.permissions import (
    IsOwnerOrAdmin,
    IsVerifiedUser,
    can_edit_profile,
    can_view_profile,
)
from apps.users.serializers import (
    CustomerNotificationSerializer,
    ProfileSerializer,
    UserRegistrationSerializer,
    UserSerializer,
)

User = get_user_model()


class UsersStandardizationTests(TestCase):
    """Test suite driving the refactor and standardization of the users app (Issue #9)."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="testcustomer",
            email="testcustomer@example.com",
            password="password123",
            first_name="Test",
            last_name="Customer",
        )
        self.staff_user = User.objects.create_user(
            username="teststaff",
            email="teststaff@example.com",
            password="password123",
            is_staff=True,
        )
        self.other_user = User.objects.create_user(
            username="otheruser",
            email="otheruser@example.com",
            password="password123",
        )

        self.profile = Profile.objects.get_or_create(user=self.user)[0]
        self.profile.status = Profile.Status.VERIFIED
        self.profile.phone = "09123456789"
        self.profile.fb_username = "testfb"
        self.profile.save()
        self.user.refresh_from_db()

        self.other_profile = Profile.objects.get_or_create(user=self.other_user)[0]
        self.other_profile.status = Profile.Status.UNVERIFIED
        self.other_profile.phone = "09987654321"
        self.other_profile.fb_username = "otherfb"
        self.other_profile.save()
        self.other_user.refresh_from_db()

        try:
            from allauth.socialaccount.models import SocialApp
            from django.contrib.sites.models import Site

            site = Site.objects.get_current()
            app, _ = SocialApp.objects.get_or_create(
                provider="google",
                defaults={"name": "Google", "client_id": "test", "secret": "test"},
            )
            app.sites.add(site)
        except Exception:  # noqa: S110
            pass

        self.client = Client()

    def test_views_module_consolidated(self):
        """Enforce acceptance criterion: users/views.py is a file and users/views directory is deleted."""
        users_dir = Path(__file__).resolve().parent.parent
        self.assertTrue(
            (users_dir / "views.py").is_file(), "users/views.py should be a file"
        )
        self.assertFalse(
            (users_dir / "views").is_dir(), "users/views directory should be deleted"
        )

    def test_services_module_consolidated(self):
        """Enforce acceptance criterion: users/services.py is a file and users/services directory is deleted."""
        users_dir = Path(__file__).resolve().parent.parent
        self.assertTrue(
            (users_dir / "services.py").is_file(), "users/services.py should be a file"
        )
        self.assertFalse(
            (users_dir / "services").is_dir(),
            "users/services directory should be deleted",
        )

    def test_queries_directory_removed(self):
        """Enforce acceptance criterion: users/queries/ directory deleted."""
        users_dir = Path(__file__).resolve().parent.parent
        self.assertFalse(
            (users_dir / "queries").exists(),
            "users/queries directory should be deleted",
        )

    def test_no_file_exceeds_300_lines(self):
        """Enforce architectural guideline: no file in users exceeds 300 lines."""
        users_dir = Path(__file__).resolve().parent.parent
        oversized_files = []

        for py_file in users_dir.rglob("*.py"):
            if "migrations" in py_file.parts:
                continue
            with open(py_file, encoding="utf-8") as f:
                lines = f.readlines()
                if len(lines) > 300:
                    oversized_files.append((py_file.name, len(lines)))

        self.assertEqual(
            oversized_files, [], f"Files exceeding 300 lines: {oversized_files}"
        )

    def test_permissions_module(self):
        """Verify permissions classes in apps/users/permissions.py."""
        rf = APIRequestFactory()

        # IsOwnerOrAdmin
        perm = IsOwnerOrAdmin()
        req_auth = rf.get("/users/profile/")
        req_auth.user = self.user
        self.assertTrue(perm.has_permission(req_auth, None))
        self.assertTrue(perm.has_object_permission(req_auth, None, self.profile))
        self.assertFalse(perm.has_object_permission(req_auth, None, self.other_profile))

        req_staff = rf.get("/users/profile/")
        req_staff.user = self.staff_user
        self.assertTrue(perm.has_object_permission(req_staff, None, self.other_profile))

        # IsVerifiedUser
        verified_perm = IsVerifiedUser()
        self.assertTrue(verified_perm.has_permission(req_auth, None))
        req_other = rf.get("/users/profile/")
        req_other.user = self.other_user
        self.assertFalse(verified_perm.has_permission(req_other, None))

        # Helpers
        self.assertTrue(can_view_profile(self.user, self.profile))
        self.assertFalse(can_view_profile(self.other_user, self.profile))
        self.assertTrue(can_view_profile(self.staff_user, self.profile))
        self.assertTrue(can_edit_profile(self.user, self.profile))

    def test_filters_module(self):
        """Verify filtering helpers in apps/users/filters.py."""
        qs = Profile.objects.all()

        verified_qs = apply_profile_filters(qs, status=Profile.Status.VERIFIED)
        self.assertIn(self.profile, verified_qs)
        self.assertNotIn(self.other_profile, verified_qs)

        class_filtered = ProfileFilter.apply(qs, status=Profile.Status.UNVERIFIED)
        self.assertIn(self.other_profile, class_filtered)
        self.assertNotIn(self.profile, class_filtered)

        search_qs = ProfileFilter.apply(qs, search_query="testcustomer")
        self.assertIn(self.profile, search_qs)
        self.assertNotIn(self.other_profile, search_qs)

        user_qs = User.objects.all()
        active_users = apply_user_filters(user_qs, is_staff=True)
        self.assertIn(self.staff_user, active_users)
        self.assertNotIn(self.user, active_users)

    def test_serializers_module(self):
        """Verify DRF serializers in apps/users/serializers.py."""
        profile_data = ProfileSerializer(self.profile).data
        self.assertEqual(profile_data["phone"], "09123456789")
        self.assertEqual(profile_data["status"], Profile.Status.VERIFIED)

        user_data = UserSerializer(self.user).data
        self.assertEqual(user_data["username"], "testcustomer")
        self.assertIn("profile", user_data)

        notif = Notification.objects.create(
            user=self.user,
            message="Test notification",
            audience=Notification.Audience.CUSTOMER,
        )
        notif_data = CustomerNotificationSerializer(notif).data
        self.assertEqual(notif_data["message"], "Test notification")

        reg_serializer = UserRegistrationSerializer(
            data={
                "email": "new@example.com",
                "password": "SecurePassword123!",
                "confirm_password": "SecurePassword123!",
            }
        )

        self.assertTrue(reg_serializer.is_valid())

        mismatch_serializer = UserRegistrationSerializer(
            data={
                "email": "new@example.com",
                "password": "password1",
                "confirm_password": "password2",
            }
        )
        self.assertFalse(mismatch_serializer.is_valid())

    def test_profile_queryset_methods(self):
        """Verify ProfileQuerySet methods on Profile.objects."""
        self.assertIsInstance(Profile.objects.all(), ProfileQuerySet)

        verified = Profile.objects.verified()
        self.assertIn(self.profile, verified)
        self.assertNotIn(self.other_profile, verified)

        unverified = Profile.objects.unverified()
        self.assertIn(self.other_profile, unverified)
        self.assertNotIn(self.profile, unverified)

        search_result = Profile.objects.search("testcustomer")
        self.assertIn(self.profile, search_result)
        self.assertNotIn(self.other_profile, search_result)

        profiles_with_user = Profile.objects.with_user()
        self.assertIn(self.profile, profiles_with_user)
        self.assertIn(self.other_profile, profiles_with_user)

    def test_views_endpoints(self):
        """Verify standard user views respond correctly."""
        self.client.force_login(self.user)

        response = self.client.get(reverse("about"))
        self.assertEqual(response.status_code, 200)

        response = self.client.get(reverse("signup"))
        self.assertEqual(response.status_code, 200)

        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)

        response = self.client.get(reverse("profile"))
        self.assertEqual(response.status_code, 200)
