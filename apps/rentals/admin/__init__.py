"""
Admin package for the rentals app.
"""

from .car import CarAdmin
from .car_instance import CarInstanceAdmin
from .driver import DriverAdmin

__all__ = [
    "CarAdmin",
    "CarInstanceAdmin",
    "DriverAdmin",
]
