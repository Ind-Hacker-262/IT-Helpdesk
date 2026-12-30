from django.urls import path

from . import views

app_name = "assets"

urlpatterns = [
    path("", views.device_list, name="device_list"),
    path("create/", views.device_create, name="device_create"),
    path("categories/", views.category_list, name="category_list"),
    path("qr/print/", views.qr_print_view, name="qr_print"),
    path("qr/bulk-generate/", views.qr_bulk_generate, name="qr_bulk_generate"),
    path("qr/export-zip/", views.qr_export_zip, name="qr_export_zip"),
    path("qr/export-pdf/", views.qr_export_pdf, name="qr_export_pdf"),
    path("<int:pk>/", views.device_detail, name="device_detail"),
    path("<int:pk>/edit/", views.device_edit, name="device_edit"),
    path("<int:pk>/toggle/", views.device_toggle_active, name="device_toggle"),
    path("<int:pk>/qr/regenerate/", views.regenerate_qr, name="qr_regenerate"),
    path("<int:pk>/qr/image/", views.qr_image_view, name="qr_image"),
    path("<int:pk>/qr/download/", views.download_qr_png, name="qr_download"),
]
