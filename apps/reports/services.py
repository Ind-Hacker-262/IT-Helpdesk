import io
from datetime import datetime, timedelta

from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Q
from django.db.models.functions import TruncMonth
from django.utils import timezone
from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.accounts.models import Role, User
from apps.assets.models import Device
from apps.departments.models import Department
from apps.tickets.models import ComplaintItem, Priority, Ticket, TicketStatus


def get_admin_dashboard_data(is_super_admin: bool = False) -> dict:
    """Compute real database metrics and Chart.js datasets for Admin / Super Admin dashboards."""
    tickets = Ticket.objects.all()
    counts = {
        "total": tickets.count(),
        "new": tickets.filter(overall_status=TicketStatus.NEW).count(),
        "assigned": tickets.filter(overall_status=TicketStatus.ASSIGNED).count(),
        "in_progress": tickets.filter(overall_status=TicketStatus.IN_PROGRESS).count(),
        "on_hold": tickets.filter(overall_status=TicketStatus.ON_HOLD).count(),
        "resolved": tickets.filter(overall_status=TicketStatus.RESOLVED).count(),
        "closed": tickets.filter(overall_status=TicketStatus.CLOSED).count(),
        "reopened": tickets.filter(overall_status=TicketStatus.REOPENED).count(),
        "escalated": tickets.filter(overall_status=TicketStatus.ESCALATED).count(),
        "overdue": tickets.filter(is_overdue=True).exclude(overall_status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED]).count(),
    }

    critical_tickets = (
        tickets.filter(priority=Priority.CRITICAL)
        .exclude(overall_status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED])
        .select_related("department", "device")[:10]
    )

    # Department-wise complaints
    dept_rows = list(
        Department.objects.filter(is_active=True)
        .annotate(ticket_count=Count("tickets"))
        .order_by("-ticket_count", "name")[:10]
    )

    # Monthly ticket trends (last 12 months)
    since = timezone.now() - timedelta(days=365)
    monthly_rows = list(
        tickets.filter(created_at__gte=since)
        .annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(total=Count("id"))
        .order_by("month")
    )

    # Priority distribution
    priority_map = dict(
        tickets.values("priority").annotate(total=Count("id")).values_list("priority", "total")
    )

    # Technician performance (resolved items)
    tech_rows = list(
        User.objects.filter(role__code=Role.TECHNICIAN, is_active=True)
        .annotate(
            resolved_items=Count(
                "assigned_complaints",
                filter=Q(assigned_complaints__status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED]),
            )
        )
        .order_by("-resolved_items", "full_name")[:10]
    )

    # Resolution time (average hours per department for resolved tickets)
    res_expr = ExpressionWrapper(F("resolved_at") - F("created_at"), output_field=DurationField())
    res_rows = list(
        tickets.filter(resolved_at__isnull=False)
        .values("department__name")
        .annotate(avg_dur=Avg(res_expr))
        .order_by("department__name")[:10]
    )

    # Device-wise complaints (top 10)
    device_rows = list(
        Device.objects.annotate(ticket_count=Count("tickets"))
        .filter(ticket_count__gt=0)
        .order_by("-ticket_count", "asset_id")[:10]
    )

    charts = {
        "department": {
            "labels": [d.name for d in dept_rows],
            "values": [d.ticket_count for d in dept_rows],
        },
        "monthly": {
            "labels": [r["month"].strftime("%Y-%m") for r in monthly_rows if r["month"]],
            "values": [r["total"] for r in monthly_rows if r["month"]],
        },
        "priority": {
            "labels": [label for _, label in Priority.CHOICES],
            "values": [priority_map.get(code, 0) for code, _ in Priority.CHOICES],
        },
        "technician": {
            "labels": [t.full_name or t.username for t in tech_rows],
            "values": [t.resolved_items for t in tech_rows],
        },
        "resolution_time": {
            "labels": [r["department__name"] for r in res_rows],
            "values": [round(r["avg_dur"].total_seconds() / 3600.0, 2) if r["avg_dur"] else 0 for r in res_rows],
        },
        "device": {
            "labels": [f"{d.asset_id}" for d in device_rows],
            "values": [d.ticket_count for d in device_rows],
        },
    }

    org_stats = None
    if is_super_admin:
        resolved_qs = tickets.filter(overall_status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED])
        resolved_total = resolved_qs.count()
        within_sla = resolved_qs.filter(is_overdue=False).count()
        sla_compliance = round((within_sla / resolved_total) * 100, 1) if resolved_total else 100.0
        org_stats = {
            "departments_count": Department.objects.filter(is_active=True).count(),
            "devices_count": Device.objects.filter(is_active=True).count(),
            "users_count": User.objects.filter(is_active=True).count(),
            "sla_compliance_pct": sla_compliance,
        }

    return {
        "counts": counts,
        "critical_tickets": critical_tickets,
        "charts": charts,
        "org_stats": org_stats,
    }


def get_technician_dashboard_data(user: User) -> dict:
    """Compute real database metrics for a Technician's personal queue."""
    items = ComplaintItem.objects.filter(assigned_technician=user).select_related(
        "ticket", "ticket__department", "ticket__device"
    )
    now = timezone.now()
    counts = {
        "assigned": items.count(),
        "pending_acceptance": items.filter(status=TicketStatus.ASSIGNED).count(),
        "in_progress": items.filter(status__in=[TicketStatus.ACCEPTED, TicketStatus.IN_PROGRESS]).count(),
        "on_hold": items.filter(status=TicketStatus.ON_HOLD).count(),
        "resolved": items.filter(status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED]).count(),
        "overdue": items.filter(
            ticket__resolution_due_at__lt=now,
        ).exclude(status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED]).count(),
    }
    active_items = items.exclude(status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED]).order_by(
        "-priority", "ticket__resolution_due_at"
    )[:25]
    return {"counts": counts, "active_items": active_items}


def filter_tickets_for_report(params: dict):
    """Build filtered ticket queryset and period preset."""
    qs = Ticket.objects.select_related("department", "device").prefetch_related("items", "items__assigned_technician")

    report_type = params.get("report_type", "summary")
    date_from = params.get("date_from", "").strip()
    date_to = params.get("date_to", "").strip()
    department_id = params.get("department", "").strip()
    device_id = params.get("device", "").strip()
    technician_id = params.get("technician", "").strip()
    status = params.get("status", "").strip()
    priority = params.get("priority", "").strip()

    now = timezone.localtime()
    if not date_from and not date_to:
        if report_type == "daily":
            qs = qs.filter(created_at__date=now.date())
        elif report_type == "weekly":
            qs = qs.filter(created_at__gte=now - timedelta(days=7))
        elif report_type == "monthly":
            qs = qs.filter(created_at__gte=now - timedelta(days=30))

    if date_from:
        try:
            d_from = datetime.strptime(date_from, "%Y-%m-%d").date()
            qs = qs.filter(created_at__date__gte=d_from)
        except ValueError:
            pass
    if date_to:
        try:
            d_to = datetime.strptime(date_to, "%Y-%m-%d").date()
            qs = qs.filter(created_at__date__lte=d_to)
        except ValueError:
            pass
    if department_id:
        qs = qs.filter(department_id=department_id)
    if device_id:
        qs = qs.filter(device_id=device_id)
    if technician_id:
        qs = qs.filter(items__assigned_technician_id=technician_id).distinct()
    if status:
        qs = qs.filter(overall_status=status)
    if priority:
        qs = qs.filter(priority=priority)
    if report_type == "overdue":
        qs = qs.filter(is_overdue=True).exclude(overall_status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED])

    return qs.order_by("-created_at")


def build_report_rows(queryset, report_type: str) -> tuple[list[str], list[list[str]]]:
    """Return (headers, rows) for tabular display, Excel, and PDF export."""
    if report_type == "department":
        headers = ["Department", "Total Tickets", "Open", "Resolved/Closed", "Overdue"]
        rows = []
        dept_stats = (
            queryset.values("department__name")
            .annotate(
                total=Count("id"),
                resolved=Count("id", filter=Q(overall_status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED])),
                overdue=Count("id", filter=Q(is_overdue=True)),
            )
            .order_by("-total")
        )
        for r in dept_stats:
            rows.append([
                r["department__name"] or "—",
                str(r["total"]),
                str(r["total"] - r["resolved"]),
                str(r["resolved"]),
                str(r["overdue"]),
            ])
        return headers, rows

    if report_type == "technician":
        headers = ["Technician", "Assigned Items", "In Progress / On Hold", "Resolved / Closed"]
        ticket_ids = list(queryset.values_list("id", flat=True))
        items = ComplaintItem.objects.filter(ticket_id__in=ticket_ids, assigned_technician__isnull=False)
        tech_stats = (
            items.values("assigned_technician__full_name", "assigned_technician__username")
            .annotate(
                total=Count("id"),
                active=Count("id", filter=Q(status__in=[TicketStatus.ACCEPTED, TicketStatus.IN_PROGRESS, TicketStatus.ON_HOLD])),
                resolved=Count("id", filter=Q(status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED])),
            )
            .order_by("-total")
        )
        rows = []
        for r in tech_stats:
            name = r["assigned_technician__full_name"] or r["assigned_technician__username"]
            rows.append([name, str(r["total"]), str(r["active"]), str(r["resolved"])])
        return headers, rows

    if report_type == "device":
        headers = ["Asset ID", "Device Name", "Department", "Tickets"]
        rows = []
        dev_stats = (
            queryset.filter(device__isnull=False)
            .values("device__asset_id", "device__name", "department__name")
            .annotate(total=Count("id"))
            .order_by("-total")
        )
        for r in dev_stats:
            rows.append([r["device__asset_id"], r["device__name"], r["department__name"], str(r["total"])])
        return headers, rows

    if report_type == "priority":
        headers = ["Priority", "Total", "Open", "Overdue"]
        rows = []
        prio_stats = (
            queryset.values("priority")
            .annotate(
                total=Count("id"),
                open_cnt=Count("id", filter=~Q(overall_status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED])),
                overdue=Count("id", filter=Q(is_overdue=True)),
            )
            .order_by("priority")
        )
        for r in prio_stats:
            rows.append([r["priority"], str(r["total"]), str(r["open_cnt"]), str(r["overdue"])])
        return headers, rows

    headers = [
        "Ticket #",
        "Department",
        "Device",
        "Reporter",
        "Priority",
        "Status",
        "Items (Resolved/Total)",
        "SLA Due",
        "Overdue",
        "Resolution Hours",
        "Created",
    ]
    rows = []
    for t in queryset[:500]:
        res_hours = "—"
        if t.resolved_at and t.created_at:
            res_hours = f"{(t.resolved_at - t.created_at).total_seconds() / 3600.0:.1f}"
        rows.append([
            t.ticket_number,
            t.department.name,
            t.device.asset_id if t.device else "General",
            t.reporter_name,
            t.get_priority_display(),
            t.get_overall_status_display(),
            f"{t.resolved_items_count}/{t.total_items_count}",
            t.resolution_due_at.strftime("%Y-%m-%d %H:%M") if t.resolution_due_at else "—",
            "Yes" if t.is_overdue else "No",
            res_hours,
            t.created_at.strftime("%Y-%m-%d %H:%M"),
        ])
    return headers, rows


def export_report_excel(title: str, headers: list[str], rows: list[list[str]]) -> bytes:
    """Generate a styled Excel (.xlsx) report using openpyxl."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Helpdesk Report"
    ws.append([title])
    ws.append([f"Generated: {timezone.localtime():%Y-%m-%d %H:%M}"])
    ws.append([])
    ws.append(headers)
    for row in rows:
        ws.append(row)

    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 3, 12), 42)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_report_pdf(title: str, headers: list[str], rows: list[list[str]]) -> bytes:
    """Generate a landscape A4 PDF report using ReportLab."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    styles = getSampleStyleSheet()
    elements = [
        Paragraph(title, styles["Heading2"]),
        Paragraph(f"Generated: {timezone.localtime():%Y-%m-%d %H:%M}", styles["Normal"]),
        Spacer(1, 12),
    ]

    table_data = [headers] + (rows or [["No records found"] + [""] * (len(headers) - 1)])
    tbl = Table(table_data, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(tbl)
    doc.build(elements)
    return buf.getvalue()
