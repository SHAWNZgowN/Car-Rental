"""
Admin Panel Notification Views

Handles notification management for staff.
"""
import json

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse
from django.contrib.auth.decorators import login_required, user_passes_test
from django.views.decorators.http import require_POST

from admin_panel.models import Notification
from admin_panel.utils import in_staff_group


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def mark_notification_read(request, notification_id):
    """
    Marks a notification as read and returns HX-Redirect header
    to navigate the user to the notification's link.
    """
    notification = get_object_or_404(Notification, id=notification_id, user=request.user)
    
    notification.is_read = True
    notification.save(update_fields=['is_read'])
    
    redirect_url = notification.link if notification.link else '/admin_panel/adminBookings/'
    
    response = HttpResponse(status=200)
    response['HX-Redirect'] = redirect_url
    
    return response


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def mark_all_notifications_read(request):
    """Marks all unread notifications for the current user as read."""
    Notification.objects.filter(
        user=request.user,
        is_read=False
    ).update(is_read=True)
    
    response = HttpResponse(status=200)
    response['HX-Trigger'] = json.dumps({'notificationsUpdated': None})
    
    return response


def htmx_messages(request):
    """Render HTMX messages partial."""
    return render(request, 'admin_panel/partials/_htmx_messages.html')


@login_required(login_url='signIn')
def confirmation_modal(request):
    """
    Return confirmation modal content with dynamic context.
    
    Query Parameters:
        - title: Modal title (default: "Confirm Action")
        - message: Confirmation message (default: "Are you sure?")
        - confirm_url: URL to POST to on confirm
        - type: 'danger', 'warning', or 'info' (default: 'info')
        - icon: FontAwesome icon class (optional)
        - confirm_text: Confirm button text (default: "Confirm")
        - cancel_text: Cancel button text (default: "Cancel")
    """
    context = {
        'title': request.GET.get('title', 'Confirm Action'),
        'message': request.GET.get('message', 'Are you sure you want to proceed?'),
        'confirm_url': request.GET.get('confirm_url', ''),
        'type': request.GET.get('type', 'info'),
        'icon': request.GET.get('icon', ''),
        'confirm_text': request.GET.get('confirm_text', 'Confirm'),
        'cancel_text': request.GET.get('cancel_text', 'Cancel'),
    }
    return render(request, 'partials/_confirmation_modal.html', context)

