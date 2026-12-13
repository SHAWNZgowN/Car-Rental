"""Private storage backends and delivery helpers for sensitive identity documents."""

import mimetypes
import os
import time
from pathlib import Path

import cloudinary.uploader
import cloudinary.utils
from cloudinary_storage.storage import MediaCloudinaryStorage
from django.core.files.storage import storages
from django.http import FileResponse, Http404, HttpResponseRedirect


def get_private_document_storage():
    """Return the configured private storage backend at runtime."""
    return storages["private_documents"]


def build_private_document_response(doc_field):
    """Return a time-limited signed redirect or private no-store file stream."""
    if not doc_field or not doc_field.name:
        raise Http404

    if hasattr(doc_field.storage, "signed_url"):
        response = HttpResponseRedirect(doc_field.storage.signed_url(doc_field.name))
        response["Cache-Control"] = "private, no-store"
        return response

    if not doc_field.storage.exists(doc_field.name):
        raise Http404

    content_type = mimetypes.guess_type(doc_field.name)[0] or "application/octet-stream"
    response = FileResponse(doc_field.open("rb"), content_type=content_type)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Disposition"] = f'inline; filename="{Path(doc_field.name).name}"'
    return response


class PrivateCloudinaryStorage(MediaCloudinaryStorage):
    """Store sensitive identity documents as authenticated Cloudinary assets."""

    def _upload(self, name, content):
        options = {
            "use_filename": True,
            "resource_type": self._get_resource_type(name),
            "tags": self.TAG,
            "type": "authenticated",
        }
        folder = os.path.dirname(name)
        if folder:
            options["folder"] = folder
        return cloudinary.uploader.upload(content, **options)

    def url(self, name: str) -> str:
        """Fail closed so private assets are never exposed via permanent public URLs."""
        raise ValueError(
            "Private documents must be accessed via the authenticated document view."
        )

    def signed_url(self, name: str, expires_in: int = 300) -> str:
        """Generate a genuinely time-expiring signed download URL for an authenticated asset."""
        prefixed = self._prepend_prefix(name)
        public_id, ext = os.path.splitext(prefixed)
        fmt = ext.lstrip(".")
        return cloudinary.utils.private_download_url(
            public_id,
            fmt,
            resource_type=self._get_resource_type(name),
            type="authenticated",
            expires_at=int(time.time()) + expires_in,
            attachment=False,
        )

    def delete(self, name: str) -> bool:
        """Delete an authenticated Cloudinary asset."""
        public_id, _ = os.path.splitext(self._prepend_prefix(name))
        response = cloudinary.uploader.destroy(
            public_id,
            invalidate=True,
            resource_type=self._get_resource_type(name),
            type="authenticated",
        )
        return response.get("result") == "ok"
