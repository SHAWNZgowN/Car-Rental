"""Template filters for public media optimization."""

from django import template

register = template.Library()

_CLOUDINARY_UPLOAD_MARKER = "/image/upload/"


@register.filter
def optimize_car_image(url: str, width: int = 800) -> str:
    """Insert Cloudinary f_auto,q_auto,w_<width>,c_limit transforms on public uploads."""
    if not url or "res.cloudinary.com/" not in url or _CLOUDINARY_UPLOAD_MARKER not in url:
        return url
    prefix, suffix = url.split(_CLOUDINARY_UPLOAD_MARKER, 1)
    if suffix.startswith("f_auto,q_auto"):
        return url
    return f"{prefix}{_CLOUDINARY_UPLOAD_MARKER}f_auto,q_auto,w_{width},c_limit/{suffix}"
