"""Customer intake domain service for guest/user resolution and customer binding."""

from __future__ import annotations

import logging
from typing import Any

from django.contrib.auth.models import User

from apps.users.models import Profile

logger = logging.getLogger(__name__)

PERSONAL_INFO_SESSION_KEY = "personal_info"


class CustomerIntakeService:
    """Service handling customer data extraction, binding, and profile updates."""

    SESSION_KEY = PERSONAL_INFO_SESSION_KEY

    @classmethod
    def build_step_two_state(cls, source: Any = None) -> dict[str, str]:
        """Build dictionary state representing Step 2 personal info inputs."""
        if not source:
            return {"first_name": "", "last_name": "", "fb_username": "", "phone": ""}

        return {
            "first_name": source.get("first_name", ""),
            "last_name": source.get("last_name", ""),
            "fb_username": source.get("fb_username", ""),
            "phone": source.get("phone", ""),
        }

    @classmethod
    def build_step_two_context(
        cls,
        request,
        car,
        *,
        step_state: dict[str, str] | None = None,
        field_errors: dict | None = None,
    ) -> dict[str, Any]:
        """Build context required for rendering Step 2 personal info form."""
        session_info = request.session.get(cls.SESSION_KEY, {})
        return {
            "step_state": step_state or cls.build_step_two_state(session_info),
            "session_info": session_info,
            "field_errors": field_errors or {},
            "car": car,
        }

    @classmethod
    def store_personal_info(
        cls, request, cleaned_data: dict[str, Any]
    ) -> dict[str, Any]:
        """Store cleaned step two personal info into user session."""
        request.session[cls.SESSION_KEY] = {
            "first_name": cleaned_data["first_name"],
            "last_name": cleaned_data["last_name"],
            "fb_username": cleaned_data["fb_username"],
            "phone": cleaned_data["phone"],
        }
        request.session.modified = True
        return request.session[cls.SESSION_KEY]

    @classmethod
    def store_verified_personal_info(cls, request) -> dict[str, Any]:
        """Preload personal info into session from verified user profile."""
        profile = getattr(request.user, "profile", None)
        request.session[cls.SESSION_KEY] = {
            "first_name": request.user.first_name or "",
            "last_name": request.user.last_name or "",
            "fb_username": profile.fb_username or "" if profile else "",
            "phone": profile.phone or "" if profile else "",
        }
        request.session.modified = True
        return request.session[cls.SESSION_KEY]

    @classmethod
    def update_customer_profile(
        cls,
        user: User,
        personal_info: dict[str, Any],
        files: Any,
        *,
        with_driver: bool = False,
    ) -> Profile:
        """Update User and Profile models using personal info and uploaded files."""
        profile, _ = Profile.objects.get_or_create(user=user)

        first_name = personal_info.get("first_name")
        last_name = personal_info.get("last_name")
        user_updated_fields: list[str] = []
        if first_name and user.first_name != first_name:
            user.first_name = first_name
            user_updated_fields.append("first_name")
        if last_name and user.last_name != last_name:
            user.last_name = last_name
            user_updated_fields.append("last_name")
        if user_updated_fields:
            user.save(update_fields=user_updated_fields)

        profile.fb_username = personal_info.get("fb_username")
        profile.phone = personal_info.get("phone")

        if "valid_id_front" in files:
            profile.valid_id_front = files["valid_id_front"]
        if "valid_id_back" in files:
            profile.valid_id_back = files["valid_id_back"]
        if not with_driver:
            if "drivers_license_front" in files:
                profile.drivers_license_front = files["drivers_license_front"]
            if "drivers_license_back" in files:
                profile.drivers_license_back = files["drivers_license_back"]

        profile.save()
        return profile
