from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.views.static import serve
from django.urls import re_path

admin.site.site_header = "Mirako Homes Admin"
admin.site.site_title = "Mirako Homes Admin"
admin.site.index_title = "Mirako Homes Admin"

urlpatterns = [
    # path('admin/', admin.site.urls),
    path('HQ/', admin.site.urls),
    path("", include("web.urls")),
    path("ckeditor5/", include('django_ckeditor_5.urls')),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)