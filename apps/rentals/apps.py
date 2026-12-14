from django.apps import AppConfig


class RentalsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.rentals"
    label = "rentals"

    def ready(self):
        from django.db import transaction
        from django.db.models.signals import post_delete, post_save

        from apps.bookings.models import Booking
        from apps.rentals.models import Car, CarInstance
        from apps.rentals.services import invalidate_catalog_cache

        def _on_catalog_change(sender, **kwargs):
            transaction.on_commit(invalidate_catalog_cache)

        for model in (Car, CarInstance, Booking):
            post_save.connect(
                _on_catalog_change,
                sender=model,
                weak=False,
                dispatch_uid=f"rentals_catalog_cache_save_{model._meta.label_lower}",
            )
            post_delete.connect(
                _on_catalog_change,
                sender=model,
                weak=False,
                dispatch_uid=f"rentals_catalog_cache_delete_{model._meta.label_lower}",
            )
