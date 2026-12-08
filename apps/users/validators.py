"""Validation helpers for sensitive customer identity document uploads."""

from pathlib import Path

from django.core.exceptions import ValidationError
from PIL import Image

MAX_IDENTITY_DOCUMENT_SIZE = 5 * 1024 * 1024  # 5 MB
ALLOWED_IDENTITY_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
ALLOWED_IDENTITY_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})


def validate_identity_document(uploaded_file) -> None:
    """Validate that an uploaded identity document is a non-empty raster image within size limits."""
    if not uploaded_file or getattr(uploaded_file, "size", 0) <= 0:
        raise ValidationError("Uploaded file is empty.")

    if uploaded_file.size > MAX_IDENTITY_DOCUMENT_SIZE:
        raise ValidationError("File size must not exceed 5 MB.")

    ext = Path(uploaded_file.name or "").suffix.lower()
    if ext not in ALLOWED_IDENTITY_EXTENSIONS:
        raise ValidationError("Only JPG, PNG, and WEBP image files are allowed.")

    uploaded_file.seek(0)
    try:
        with Image.open(uploaded_file) as img:
            img.verify()
            img_format = (img.format or "").upper()
    except Exception as exc:
        raise ValidationError("Upload a valid image file.") from exc
    finally:
        uploaded_file.seek(0)

    if img_format not in ALLOWED_IDENTITY_FORMATS:
        raise ValidationError("Only JPG, PNG, and WEBP image files are allowed.")
