"""
HTMX Messages Middleware

This middleware automatically injects HX-Trigger headers into responses
for HTMX requests that have messages. This allows client-side toast
notifications to be triggered seamlessly.

The middleware works in conjunction with config.utils.messages.add_message()
to provide a unified message system for both MPA and SPA flows.
"""

import json


class HTMXMessagesMiddleware:
    """
    Middleware that injects HX-Trigger headers for HTMX message delivery.
    
    This middleware runs after view processing and checks if the request
    has HTMX messages stored (via add_message utility). If messages exist,
    it injects them into the HX-Trigger response header as JSON.
    
    The Alpine.js toast component listens for the 'showToast' event and
    displays the message as a bottom-right toast notification.
    
    Must be placed AFTER MessageMiddleware in settings.MIDDLEWARE.
    """
    
    def __init__(self, get_response):
        """
        One-time configuration and initialization.
        
        Args:
            get_response: The next middleware in the chain or the view
        """
        self.get_response = get_response
    
    def __call__(self, request):
        """
        Process the request and inject HX-Trigger header if needed.
        
        Args:
            request: Django HttpRequest object
            
        Returns:
            HttpResponse with potentially modified headers
        """
        # Get the response from the next middleware or view
        response = self.get_response(request)
        
        # Only process if this is an HTMX request with messages
        if request.headers.get('HX-Request') and hasattr(request, '_htmx_messages'):
            messages = request._htmx_messages
            
            if messages:
                # Get the first message (most recent for this request)
                # Note: We only send one message per HTMX request to avoid overwhelming the user
                message_data = messages[0]
                
                # Prepare HX-Trigger header payload
                trigger_data = {
                    'showToast': {
                        'message': message_data['message'],
                        'level': message_data['level']
                    }
                }
                
                # Check if HX-Trigger header already exists
                existing_trigger = response.get('HX-Trigger')
                
                if existing_trigger:
                    # Merge with existing triggers
                    try:
                        existing_data = json.loads(existing_trigger)
                        existing_data.update(trigger_data)
                        response['HX-Trigger'] = json.dumps(existing_data)
                    except (json.JSONDecodeError, TypeError):
                        # If existing trigger is not valid JSON, replace it
                        response['HX-Trigger'] = json.dumps(trigger_data)
                else:
                    # Set new HX-Trigger header
                    response['HX-Trigger'] = json.dumps(trigger_data)
        
        return response
