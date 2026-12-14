from django.apps import AppConfig


class AdminPanelConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.admin_panel"
    label = "admin_panel"

    def ready(self):
        from django.db import transaction
        from django.db.models.signals import post_delete, post_save

        from apps.admin_panel.context_processors.notifications import (
            invalidate_notification_cache,
        )
        from apps.admin_panel.models import Notification

        def _on_notification_change(sender, instance, **kwargs):
            uid = instance.user_id
            transaction.on_commit(lambda: invalidate_notification_cache(uid))

        post_save.connect(
            _on_notification_change,
            sender=Notification,
            weak=False,
            dispatch_uid="admin_panel_notif_cache_save",
        )
        post_delete.connect(
            _on_notification_change,
            sender=Notification,
            weak=False,
            dispatch_uid="admin_panel_notif_cache_delete",
        )
