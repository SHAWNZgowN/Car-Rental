from apps.bookings.services.booking_intake import build_step_one_context, initialize_intake_session


def user_can_start_booking(user):
    return user.profile.can_book()


def build_booking_entry_context(request, car):
    initialize_intake_session(request, car)
    return build_step_one_context(request, car)
