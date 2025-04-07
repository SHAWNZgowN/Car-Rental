from django.urls import path
from .views import signUp, userLogin, register, signIn

urlpatterns = [
    path('', signUp, name='signup'), 
    path('login/', userLogin, name='login'), 
    path("register/", register, name="register"),
    path("signin/", signIn, name="signin"),
]
