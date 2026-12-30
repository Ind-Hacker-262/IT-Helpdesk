from django.urls import path

from . import views

app_name = "escalations"

urlpatterns = [
    path("", views.escalation_list, name="list"),
    path("ticket/<int:ticket_id>/escalate/", views.manual_escalate_view, name="manual_escalate"),
]
