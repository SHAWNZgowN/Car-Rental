from django.shortcuts import render

# Create your views here.
def adminLogin(request):
    return render(request, 'admin_panel/adminLogin.html')

def adminCars(request):
    return render(request, 'admin_panel/adminCars.html')

def adminBookings(request):
    return render(request, 'admin_panel/adminBookings.html')

def adminReport(request):
    return render(request, 'admin_panel/adminReport.html')