from django.urls import path

from . import views

app_name = "sla"

urlpatterns = [
    path("policies/", views.sla_policy_list, name="policies"),
    path("holidays/", views.holiday_list, name="holidays"),
    path("ticket/<int:ticket_id>/extend/", views.extend_ticket_sla_view, name="extend_ticket"),
    path("cron/evaluate/", views.cron_sla_evaluate, name="cron_evaluate"),
]
