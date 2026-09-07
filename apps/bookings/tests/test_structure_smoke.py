from django.test import SimpleTestCase


class BookingStructureSmokeTests(SimpleTestCase):
    def test_legacy_view_shim_exports_expected_symbols(self):
        from apps.bookings import views

        for name in [
            "booking_list",
            "checkout",
            "cancel_booking",
            "create_payment_intent",
            "attach_payment_method",
            "payment_success",
            "extension_modal",
            "request_extension",
            "create_extension_payment_intent",
            "extension_payment_success",
            "paymongo_webhook",
            "get_extension_limit",
            "finalize_extension",
        ]:
            self.assertTrue(callable(getattr(views, name)))

    def test_legacy_helper_shim_exports_expected_symbols(self):
        from apps.bookings import helpers

        for name in [
            "find_available_instance",
            "assign_car_instance_to_booking",
            "calculate_booking_costs",
            "check_and_cancel_expired_bookings",
            "generate_receipt_for_booking",
            "validate_ph_phone",
            "validate_name",
        ]:
            self.assertTrue(callable(getattr(helpers, name)))

    def test_legacy_form_shim_exports_expected_classes(self):
        from apps.bookings.forms import (
            BookingDetailsForm,
            BookingDocumentUploadForm,
            BookingPersonalInfoForm,
        )

        self.assertIsNotNone(BookingDetailsForm)
        self.assertIsNotNone(BookingDocumentUploadForm)
        self.assertIsNotNone(BookingPersonalInfoForm)
