"""
Unified message utility for hybrid MPA/SPA Django application.

This module provides a single API for adding user messages that works
seamlessly for both traditional full-page refreshes (MPA) and HTMX
partial updates (SPA).

Usage:
    from config.utils.messages import add_message
    
    def my_view(request):
        if form.is_valid():
            add_message(request, "Success!", level='success')
        else:
            add_message(request, "Please fix errors", level='error')
"""

from django.contrib import messages as django_messages


def add_message(request, message, level='info'):
    """
    Add a message that works for both MPA (full page refresh) and SPA (HTMX).
    
        This function automatically detects whether the request is an HTMX request
        and routes the message appropriately **exclusively**:
        - For MPA: Uses Django's built-in messages framework
        - For HTMX requests: Stores message for middleware to inject via HX-Trigger header
            and DOES NOT add the message to the Django session. This prevents
            persistence of HTMX-only messages across later full-page reloads.
    
    Args:
        request: Django HttpRequest object
        message (str): The message text to display
        level (str): Message level - 'success', 'error', 'warning', or 'info'
                    Defaults to 'info'
    
    Returns:
        None
    
    Example:
        # In a view function
        add_message(request, "Booking created successfully!", level='success')
        
        # For errors
        add_message(request, "Invalid booking details", level='error')
        
        # For warnings
        add_message(request, "Your session is about to expire", level='warning')
    """
    # Validate level
    valid_levels = ['success', 'error', 'warning', 'info']
    if level not in valid_levels:
        level = 'info'  # Fallback to info if invalid level
    
    # If this is an HTMX request, route the message ONLY via the HTMX path
    # so it does not persist in the Django session. Middleware will pick
    # up `request._htmx_messages` and emit an HX-Trigger header.
    if request.headers.get('HX-Request'):
        if not hasattr(request, '_htmx_messages'):
            request._htmx_messages = []

        request._htmx_messages.append({
            'message': message,
            'level': level
        })
        return

    # Non-HTMX (MPA) requests: add to Django messages framework so the
    # template rendering can display them on the next full-page response.
    message_function = getattr(django_messages, level, django_messages.info)
    message_function(request, message)


# Convenience functions for common message levels
def add_success(request, message):
    """Add a success message."""
    add_message(request, message, level='success')


def add_error(request, message):
    """Add an error message."""
    add_message(request, message, level='error')


def add_warning(request, message):
    """Add a warning message."""
    add_message(request, message, level='warning')


def add_info(request, message):
    """Add an info message."""
    add_message(request, message, level='info')
