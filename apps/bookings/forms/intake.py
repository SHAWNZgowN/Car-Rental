from django import forms
from django.utils import timezone

from apps.users.validators import validate_identity_document

from ..models import Booking, PickupLocation
from ..validators.contact import validate_name, validate_ph_phone


class BookingDetailsForm(forms.Form):
    pickup_date = forms.DateField(
        input_formats=["%Y-%m-%d"],
        error_messages={"required": "Please select valid pickup and return dates."},
    )
    return_date = forms.DateField(
        input_formats=["%Y-%m-%d"],
        error_messages={"required": "Please select valid pickup and return dates."},
    )
    pickup_time = forms.TimeField(
        input_formats=["%H:%M"],
        error_messages={
            "required": "Please select valid pickup and return dates.",
            "invalid": "Invalid date or time format entered.",
        },
    )
    pickup_location = forms.ModelChoiceField(
        queryset=PickupLocation.objects.none(),
        to_field_name="name",
        error_messages={"required": "Please enter a pickup location."},
    )
    payment_method = forms.ChoiceField(
        choices=Booking.PaymentMethod.choices,
        error_messages={"required": "Please select a payment method."},
    )
    with_driver = forms.BooleanField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["pickup_location"].queryset = PickupLocation.objects.filter(
            is_rental_office=False
        ).order_by("name")

    def clean(self):
        cleaned_data = super().clean()
        pickup_date = cleaned_data.get("pickup_date")
        return_date = cleaned_data.get("return_date")
        pickup_time = cleaned_data.get("pickup_time")

        if not pickup_date or not return_date or not pickup_time:
            return cleaned_data

        today = timezone.localdate()
        if pickup_date <= today:
            raise forms.ValidationError(
                "Bookings must be made at least 1 day in advance."
            )

        if return_date < pickup_date:
            raise forms.ValidationError(
                "Return date must be on or after the pickup date."
            )

        return cleaned_data


class BookingPersonalInfoForm(forms.Form):
    first_name = forms.CharField(max_length=50, strip=True)
    last_name = forms.CharField(max_length=50, strip=True)
    fb_username = forms.CharField(max_length=255, strip=True)
    phone = forms.CharField(max_length=20, strip=True)

    def clean_first_name(self):
        first_name = self.cleaned_data["first_name"]
        is_valid, error = validate_name(first_name, "First name")
        if not is_valid:
            raise forms.ValidationError(error)
        return first_name.strip()

    def clean_last_name(self):
        last_name = self.cleaned_data["last_name"]
        is_valid, error = validate_name(last_name, "Last name")
        if not is_valid:
            raise forms.ValidationError(error)
        return last_name.strip()

    def clean_fb_username(self):
        fb_username = self.cleaned_data["fb_username"].strip()
        if not fb_username:
            raise forms.ValidationError("Facebook username is required.")
        return fb_username

    def clean_phone(self):
        phone = self.cleaned_data["phone"]
        is_valid, normalized, error = validate_ph_phone(phone)
        if not is_valid:
            raise forms.ValidationError(error)
        return normalized


class BookingDocumentUploadForm(forms.Form):
    valid_id_front = forms.FileField(
        required=False, validators=[validate_identity_document]
    )
    valid_id_back = forms.FileField(
        required=False, validators=[validate_identity_document]
    )
    drivers_license_front = forms.FileField(
        required=False, validators=[validate_identity_document]
    )
    drivers_license_back = forms.FileField(
        required=False, validators=[validate_identity_document]
    )

    def __init__(self, *args, profile, with_driver, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile = profile
        self.with_driver = with_driver
        self.missing_documents = []

    def clean(self):
        cleaned_data = super().clean()
        missing_documents = []

        required_fields = [
            ("valid_id_front", "Valid ID (Front)"),
            ("valid_id_back", "Valid ID (Back)"),
        ]
        if not self.with_driver:
            required_fields.extend(
                [
                    ("drivers_license_front", "Driver's License (Front)"),
                    ("drivers_license_back", "Driver's License (Back)"),
                ]
            )

        for field_name, label in required_fields:
            if field_name in self.errors:
                continue
            if not (cleaned_data.get(field_name) or getattr(self.profile, field_name)):
                missing_documents.append(label)

        self.missing_documents = missing_documents
        if missing_documents:
            raise forms.ValidationError(
                "Required documents are missing: "
                + ", ".join(missing_documents)
                + ". Please upload the required documents to proceed with your booking."
            )

        return cleaned_data
