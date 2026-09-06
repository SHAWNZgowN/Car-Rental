import json
from django.conf import settings
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase

from middleware.htmx_messages import HTMXMessagesMiddleware


class HTMXMessagesMiddlewareTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.get_response = lambda request: HttpResponse("OK")
        self.middleware = HTMXMessagesMiddleware(self.get_response)

    def test_settings_references_relocated_middleware(self):
        """MIDDLEWARE setting references the top-level package and can be loaded."""
        self.assertIn(
            'middleware.htmx_messages.HTMXMessagesMiddleware',
            settings.MIDDLEWARE,
        )
        self.assertNotIn(
            'config.middleware.htmx_messages.HTMXMessagesMiddleware',
            settings.MIDDLEWARE,
        )

    def test_non_htmx_request_leaves_headers_untouched(self):
        """Non-HTMX request with messages should not inject HX-Trigger header."""
        request = self.factory.get('/')
        request._htmx_messages = [{'message': 'Hello', 'level': 'info'}]
        response = self.middleware(request)
        self.assertNotIn('HX-Trigger', response)

    def test_htmx_request_without_messages_leaves_headers_untouched(self):
        """HTMX request without _htmx_messages should not inject HX-Trigger header."""
        request = self.factory.get('/', HTTP_HX_REQUEST='true')
        response = self.middleware(request)
        self.assertNotIn('HX-Trigger', response)

    def test_htmx_request_with_messages_injects_hx_trigger(self):
        """HTMX request with _htmx_messages injects showToast trigger."""
        request = self.factory.get('/', HTTP_HX_REQUEST='true')
        request._htmx_messages = [
            {'message': 'Car saved successfully!', 'level': 'success'},
            {'message': 'Second message', 'level': 'info'},
        ]
        response = self.middleware(request)
        self.assertIn('HX-Trigger', response)
        trigger_data = json.loads(response['HX-Trigger'])
        self.assertEqual(
            trigger_data,
            {
                'showToast': {
                    'message': 'Car saved successfully!',
                    'level': 'success',
                }
            },
        )

    def test_htmx_request_merges_with_existing_hx_trigger_json(self):
        """Existing HX-Trigger header JSON is preserved and merged."""
        def custom_get_response(req):
            res = HttpResponse("OK")
            res['HX-Trigger'] = json.dumps({'refreshCars': True})
            return res

        middleware = HTMXMessagesMiddleware(custom_get_response)
        request = self.factory.get('/', HTTP_HX_REQUEST='true')
        request._htmx_messages = [{'message': 'Deleted', 'level': 'warning'}]
        response = middleware(request)

        self.assertIn('HX-Trigger', response)
        trigger_data = json.loads(response['HX-Trigger'])
        self.assertEqual(
            trigger_data,
            {
                'refreshCars': True,
                'showToast': {
                    'message': 'Deleted',
                    'level': 'warning',
                },
            },
        )

    def test_htmx_request_handles_existing_invalid_hx_trigger(self):
        """Invalid existing HX-Trigger header is safely overwritten."""
        def custom_get_response(req):
            res = HttpResponse("OK")
            res['HX-Trigger'] = 'not-valid-json'
            return res

        middleware = HTMXMessagesMiddleware(custom_get_response)
        request = self.factory.get('/', HTTP_HX_REQUEST='true')
        request._htmx_messages = [{'message': 'Error occurred', 'level': 'error'}]
        response = middleware(request)

        self.assertIn('HX-Trigger', response)
        trigger_data = json.loads(response['HX-Trigger'])
        self.assertEqual(
            trigger_data,
            {
                'showToast': {
                    'message': 'Error occurred',
                    'level': 'error',
                }
            },
        )
