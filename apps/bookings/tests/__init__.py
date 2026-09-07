"""Bookings test package.

Re-export legacy test classes so `manage.py test bookings.tests...` keeps working
after moving the app to a package-based test layout.
"""

from .test_admin import (
    BookingAdminSecurityAndQualityTests,
    BookingExtensionMixinOptimizationTests,
)
from .test_assignment import InstanceAssignmentTests
from .test_auto_cancellation import AutoCancellationTests
from .test_concurrency import ConcurrencyTests
from .test_models import BookingModelTests

__all__ = [
    "AutoCancellationTests",
    "BookingAdminSecurityAndQualityTests",
    "BookingExtensionMixinOptimizationTests",
    "BookingModelTests",
    "ConcurrencyTests",
    "InstanceAssignmentTests",
]
