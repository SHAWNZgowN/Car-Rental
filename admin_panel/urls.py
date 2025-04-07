from django.urls import path
from .views import adminLogin, adminBookings, adminCars, adminReport

urlpatterns = [
    path('', adminLogin, name='adminLogin'), 
    path('adminCars/', adminCars, name='adminCars'), 
    path('adminBookings/', adminBookings, name='adminBookings'), 
    path('adminReport/', adminReport, name='adminReport'), 
]
