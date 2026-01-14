from django.http import HttpResponseRedirect
from django.conf import settings
from .models.WebData import WebData
from .utils.utils import deactivate_expired_subscriptions

class MaintenanceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
                
        webdata = WebData.objects.first()
        maintenance_mode_active = webdata.maintenance_mode if webdata else False
        
        if maintenance_mode_active and not request.path_info.startswith('/Support/maintenance'):
            if request.path_info.startswith('/admin/'):
                return self.get_response(request)
            return HttpResponseRedirect('/Support/maintenance')
        
        if not maintenance_mode_active and request.path_info == '/Support/maintenance':
            return HttpResponseRedirect('/') 

        response = self.get_response(request)
        return response