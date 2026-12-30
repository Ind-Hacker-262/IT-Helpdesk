from django.urls import path

from . import views

urlpatterns = [
    path("report/", views.public_qr_report, name="public_general_report"),
    path("report/<str:asset_id>/", views.public_qr_report, name="qr_scan_entry"),
    path("track/<str:tracking_token>/", views.public_track_ticket, name="public_track"),
    path("track/<str:tracking_token>/confirm/", views.public_confirm_resolution, name="public_confirm"),
    path("track/<str:tracking_token>/reopen/<int:item_id>/", views.public_reopen_item, name="public_reopen"),
    path("track/<str:tracking_token>/comment/", views.public_add_comment, name="public_comment"),
]
