from django.urls import path

from . import views

app_name = "assignments"

urlpatterns = [
    path("my/", views.my_assignments, name="my_assignments"),
    path("workload/", views.workload_overview, name="workload"),
    path("item/<int:item_id>/assign/", views.assign_item_view, name="assign_item"),
    path("ticket/<int:ticket_id>/bulk-assign/", views.bulk_assign_view, name="bulk_assign"),
    path("item/<int:item_id>/accept/", views.accept_item_view, name="accept_item"),
    path("item/<int:item_id>/reject/", views.reject_item_view, name="reject_item"),
    path("item/<int:item_id>/transition/", views.transition_item_view, name="transition_item"),
]
