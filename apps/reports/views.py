from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role, User
from apps.accounts.permissions import DRFRolePermission, role_required
from apps.assets.models import Device
from apps.audit.models import AuditLog
from apps.departments.models import Department
from apps.tickets.models import Priority, TicketStatus
from .services import (
    build_report_rows,
    export_report_excel,
    export_report_pdf,
    filter_tickets_for_report,
    get_admin_dashboard_data,
    get_technician_dashboard_data,
)

REPORT_TYPE_CHOICES = [
    ("summary", "Ticket Summary & SLA Compliance"),
    ("daily", "Daily Report"),
    ("weekly", "Weekly Report"),
    ("monthly", "Monthly Report"),
    ("department", "Department-wise Report"),
    ("technician", "Technician-wise Report"),
    ("device", "Device-wise Report"),
    ("priority", "Priority-wise Report"),
    ("overdue", "Overdue Tickets Report"),
]


@login_required
def dashboard_view(request):
    """Render role-specific dashboard backed strictly by database queries."""
    if request.user.is_technician:
        data = get_technician_dashboard_data(request.user)
        return render(request, "reports/dashboard_technician.html", data)

    is_super = request.user.is_super_admin
    data = get_admin_dashboard_data(is_super_admin=is_super)
    data["is_super_admin"] = is_super
    if is_super:
        data["recent_audit"] = AuditLog.objects.select_related("actor")[:8]
    return render(request, "reports/dashboard_admin.html", data)


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def report_center(request):
    """Filterable reporting workspace with Excel and PDF exports."""
    report_type = request.GET.get("report_type", "summary")
    qs = filter_tickets_for_report(request.GET)
    headers, rows = build_report_rows(qs, report_type)

    export_fmt = request.GET.get("export", "").strip().lower()
    title = dict(REPORT_TYPE_CHOICES).get(report_type, "IT Helpdesk Report")

    if export_fmt == "xlsx":
        xlsx_bytes = export_report_excel(title, headers, rows)
        resp = HttpResponse(
            xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp["Content-Disposition"] = f'attachment; filename="helpdesk_{report_type}_report.xlsx"'
        return resp

    if export_fmt == "pdf":
        pdf_bytes = export_report_pdf(title, headers, rows)
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = f'attachment; filename="helpdesk_{report_type}_report.pdf"'
        return resp

    return render(
        request,
        "reports/report_center.html",
        {
            "report_types": REPORT_TYPE_CHOICES,
            "selected_type": report_type,
            "headers": headers,
            "rows": rows,
            "departments": Department.objects.filter(is_active=True),
            "devices": Device.objects.all(),
            "technicians": User.objects.filter(role__code=Role.TECHNICIAN),
            "status_choices": TicketStatus.CHOICES,
            "priority_choices": Priority.CHOICES,
            "filters": request.GET,
        },
    )


class DashboardChartsAPIView(APIView):
    """DRF endpoint exposing real PostgreSQL Chart.js datasets for Admin & Super Admin."""

    permission_classes = [DRFRolePermission]
    allowed_roles = (Role.SUPER_ADMIN, Role.ADMIN)

    def get(self, request):
        data = get_admin_dashboard_data(is_super_admin=request.user.is_super_admin)
        return Response(data["charts"])
