from django.urls import path

from .views import car_detail, fleet_brand, fleet_category

urlpatterns = [
    path("category/<slug:category_slug>/", fleet_category, name="fleet_category"),
    path("brand/<slug:brand_slug>/", fleet_brand, name="fleet_brand"),
    path("<slug:slug>/", car_detail, name="car_detail"),
]
