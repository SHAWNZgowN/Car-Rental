from django.urls import path
from .views import adminLogin, staff_login, adminBookings, adminCars, adminReport,  export_bookings_xlsx, revenue_data, revenue_panel, reports_panel
urlpatterns = [
    path('', adminLogin, name='adminLogin'), 
    path('staff/login/', staff_login, name='staff_login'),
    path('adminCars/', adminCars, name='adminCars'), 
    path('adminBookings/', adminBookings, name='adminBookings'), 
    path('adminReport/', adminReport, name='adminReport'), 
    path('revenue_data/', revenue_data, name='revenue_data'),
    path('revenue_panel/', revenue_panel, name='revenue_panel'),
    path('reports_panel/', reports_panel, name='reports_panel'),
    path("adminReport/export/xlsx/", export_bookings_xlsx, name="export_bookings_xlsx"),
]
