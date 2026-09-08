import logging

logger = logging.getLogger(__name__)


def build_profile_context(user):
    profile = user.profile
    google_picture = None

    try:
        google_account = user.socialaccount_set.first()
        if google_account and google_account.extra_data:
            google_picture = google_account.extra_data.get("picture")
    except Exception as e:
        logger.debug("Failed to extract Google social account picture: %s", e)

    return {
        "user": user,
        "profile": profile,
        "google_picture": google_picture,
    }


# Backwards compatibility alias
get_user_profile_data = build_profile_context
