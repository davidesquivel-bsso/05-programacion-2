from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("taller.urls")),
]
# Fotos de los productos: en desarrollo las sirve Django; en producción las sirve el servidor web (ver README)
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
