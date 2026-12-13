from django.contrib import admin
from django.utils import timezone
from django.utils.html import format_html

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    """Enhanced Notification admin with improved filtering and bulk actions"""

    list_display = (
        "title_display",
        "user_link",
        "type_badge",
        "audience_badge",
        "priority_indicator",
        "read_status",
        "delivery_status",
        "time_ago",
    )
    list_filter = (
        "notification_type",
        "audience",
        "priority",
        "is_read",
        "sent_via_sse",
        ("created_at", admin.DateFieldListFilter),
    )
    search_fields = (
        "title",
        "message",
        "user__username",
        "user__email",
        "related_booking_id",
    )
    readonly_fields = ("created_at", "read_at", "delivered_at", "sent_via_sse")
    ordering = ("-created_at",)
    list_per_page = 50
    date_hierarchy = "created_at"

    fieldsets = (
        ("Recipient", {"fields": ("user", "audience")}),
        ("Content", {"fields": ("title", "message", "notification_type", "link")}),
        (
            "Display Settings",
            {"fields": ("icon", "color", "priority"), "classes": ("collapse",)},
        ),
        (
            "Related Data",
            {"fields": ("related_booking_id", "metadata"), "classes": ("collapse",)},
        ),
        (
            "Status",
            {"fields": (("is_read", "read_at"), ("sent_via_sse", "delivered_at"))},
        ),
        ("Timestamps", {"fields": ("created_at",), "classes": ("collapse",)}),
    )

    actions = ["mark_as_read", "mark_as_unread", "resend_notification"]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.select_related("user")

    @admin.display(description="Notification")
    def title_display(self, obj):
        title = obj.title or obj.get_notification_type_display()
        icon_html = (
            format_html(
                '<i class="fa {}" style="color: {}; margin-right: 8px;"></i>',
                obj.icon,
                obj.color,
            )
            if obj.icon
            else ""
        )
        return format_html(
            '{}<span title="{}">{}</span>', icon_html, obj.message, title
        )

    @admin.display(description="User", ordering="user__username")
    def user_link(self, obj):
        return format_html(
            '<a href="/admin/auth/user/{}/change/">{}</a>',
            obj.user.id,
            obj.user.username,
        )

    @admin.display(description="Type")
    def type_badge(self, obj):
        colors = {
            "booking_created": "#3b82f6",
            "booking_approved": "#10b981",
            "booking_declined": "#ef4444",
            "booking_paid": "#8b5cf6",
            "pickup_today": "#f59e0b",
            "return_today": "#f59e0b",
            "penalty_added": "#dc2626",
            "booking_completed": "#059669",
            "payment_failed": "#dc2626",
        }
        color = colors.get(obj.notification_type, "#6b7280")
        label = obj.get_notification_type_display()
        return format_html(
            '<span style="background-color: {}; color: white; padding: 2px 8px; '
            'border-radius: 10px; font-size: 10px; font-weight: 500;">{}</span>',
            color,
            label,
        )

    @admin.display(description="Audience")
    def audience_badge(self, obj):
        icons = {
            "staff": ("👨‍💼", "#4b5563"),
            "customer": ("👤", "#0891b2"),
            "all": ("👥", "#7c3aed"),
        }
        icon, color = icons.get(obj.audience, ("📢", "#6b7280"))
        return format_html(
            '<span style="color: {};">{} {}</span>',
            color,
            icon,
            obj.get_audience_display(),
        )

    @admin.display(description="Priority")
    def priority_indicator(self, obj):
        if obj.priority == 2:
            return format_html(
                '<span style="color: #dc2626; font-weight: bold;">🔴 Urgent</span>'
            )
        elif obj.priority == 1:
            return format_html('<span style="color: #f59e0b;">🟡 High</span>')
        return format_html('<span style="color: #9ca3af;">⚪ Normal</span>')

    @admin.display(description="Read")
    def read_status(self, obj):
        if obj.is_read:
            return format_html('<span style="color: #10b981;">✓ Read</span>')
        return format_html(
            '<span style="color: #f59e0b; font-weight: bold;">● Unread</span>'
        )

    @admin.display(description="Delivery")
    def delivery_status(self, obj):
        if obj.sent_via_sse:
            return format_html(
                '<span style="color: #10b981;" title="Delivered via SSE">📡 Sent</span>'
            )
        return format_html('<span style="color: #9ca3af;">⏳ Pending</span>')

    @admin.display(description="Time", ordering="created_at")
    def time_ago(self, obj):
        now = timezone.now()
        diff = now - obj.created_at

        if diff.days > 7:
            return obj.created_at.strftime("%b %d, %Y")
        elif diff.days > 0:
            return f"{diff.days}d ago"
        elif diff.seconds > 3600:
            return f"{diff.seconds // 3600}h ago"
        elif diff.seconds > 60:
            return f"{diff.seconds // 60}m ago"
        return "Just now"

    @admin.action(description="Mark selected as read")
    def mark_as_read(self, request, queryset):
        count = queryset.filter(is_read=False).update(
            is_read=True, read_at=timezone.now()
        )
        self.message_user(request, f"{count} notification(s) marked as read.")

    @admin.action(description="Mark selected as unread")
    def mark_as_unread(self, request, queryset):
        count = queryset.update(is_read=False, read_at=None)
        self.message_user(request, f"{count} notification(s) marked as unread.")

    @admin.action(description="Mark for re-delivery")
    def resend_notification(self, request, queryset):
        count = queryset.update(sent_via_sse=False, delivered_at=None)
        self.message_user(request, f"{count} notification(s) queued for re-delivery.")

    class Media:
        css = {
            "all": [
                "https://cdnjs.cloudflare.com/ajax/libs/font-awesome/5.15.4/css/all.min.css"
            ]
        }
