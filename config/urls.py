from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("apps.accounts.urls")),
    path("", include("apps.tickets.public_urls")),
    path("departments/", include("apps.departments.urls")),
    path("assets/", include("apps.assets.urls")),
    path("tickets/", include("apps.tickets.urls")),
    path("assignments/", include("apps.assignments.urls")),
    path("sla/", include("apps.sla.urls")),
    path("escalations/", include("apps.escalations.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("reports/", include("apps.reports.urls")),
    path("audit/", include("apps.audit.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
