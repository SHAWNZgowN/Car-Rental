"""Template filters for public media optimization."""

from django import template

register = template.Library()

_CLOUDINARY_UPLOAD_MARKER = "/image/upload/"
_SRCSET_WIDTHS = (400, 800, 1200)


def _is_cloudinary_upload(url: str) -> bool:
    return bool(url and "res.cloudinary.com/" in url and _CLOUDINARY_UPLOAD_MARKER in url)


@register.filter
def optimize_car_image(url: str, width: int = 800) -> str:
    """Insert Cloudinary f_auto,q_auto,w_<width>,c_limit transforms on public uploads."""
    if not _is_cloudinary_upload(url):
        return url
    prefix, suffix = url.split(_CLOUDINARY_UPLOAD_MARKER, 1)
    if suffix.startswith("f_auto,q_auto"):
        return url
    return f"{prefix}{_CLOUDINARY_UPLOAD_MARKER}f_auto,q_auto,w_{width},c_limit/{suffix}"


@register.filter
def car_image_srcset(url: str) -> str:
    """Build responsive Cloudinary srcset (400w, 800w, 1200w) for public car uploads."""
    if not _is_cloudinary_upload(url):
        return ""
    return ", ".join(
        f"{optimize_car_image(url, width)} {width}w" for width in _SRCSET_WIDTHS
    )


@register.filter
def og_car_image(url: str) -> str:
    """Insert Cloudinary 1200x630 social crop transform for Open Graph previews."""
    if not _is_cloudinary_upload(url):
        return url
    prefix, suffix = url.split(_CLOUDINARY_UPLOAD_MARKER, 1)
    if suffix.startswith("f_auto,q_auto"):
        return url
    return (
        f"{prefix}{_CLOUDINARY_UPLOAD_MARKER}"
        f"f_auto,q_auto,w_1200,h_630,c_fill,g_auto/{suffix}"
    )
