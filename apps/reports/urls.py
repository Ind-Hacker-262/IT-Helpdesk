from django.urls import path

from . import views

app_name = "reports"

urlpatterns = [
    path("dashboard/", views.dashboard_view, name="dashboard"),
    path("", views.report_center, name="center"),
    path("api/dashboard-charts/", views.DashboardChartsAPIView.as_view(), name="api_dashboard_charts"),
]
