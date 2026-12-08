"""Private storage backends for sensitive customer identity documents."""

import os
import time

import cloudinary.uploader
import cloudinary.utils
from cloudinary_storage.storage import MediaCloudinaryStorage
from django.core.files.storage import storages


def get_private_document_storage():
    """Return the configured private storage backend at runtime."""
    return storages["private_documents"]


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

    def signed_url(self, name: str, expires_in: int = 300) -> str:
        """Generate a short-lived signed URL for an authenticated Cloudinary asset."""
        public_id = self._prepend_prefix(name)
        url, _ = cloudinary.utils.cloudinary_url(
            public_id,
            resource_type=self._get_resource_type(name),
            type="authenticated",
            sign_url=True,
            expires_at=int(time.time()) + expires_in,
            secure=True,
        )
        return url
