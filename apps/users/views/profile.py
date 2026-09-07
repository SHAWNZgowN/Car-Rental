from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from apps.users.services.profile import build_profile_context


@login_required
def profile_view(request):
    """
    Displays the user's profile page.
    Only accessible to verified users (enforced in template/nav).
    """
    return render(request, "users/profile.html", build_profile_context(request.user))
