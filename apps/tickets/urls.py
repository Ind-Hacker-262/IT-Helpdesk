from django.urls import path

from . import views

app_name = "tickets"

urlpatterns = [
    path("", views.ticket_list, name="list"),
    path("<int:pk>/", views.ticket_detail, name="detail"),
    path("<int:pk>/priority/", views.ticket_update_priority, name="update_priority"),
    path("<int:pk>/comment/", views.ticket_add_comment, name="add_comment"),
    path("attachments/<int:pk>/download/", views.download_attachment, name="download_attachment"),
]
