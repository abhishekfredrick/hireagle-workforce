"""Root URL configuration for hireagle_workforce."""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('workforce.urls')),
    path('engine/', include('engine.urls')),
    path('', include('accounts.urls')),
    path('', include('integrations.urls')),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
