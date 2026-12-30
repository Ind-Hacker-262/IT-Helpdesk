import io
import pytest
from django.urls import reverse
from openpyxl import load_workbook

from apps.departments.models import Department
from apps.tickets.models import Priority, ProblemCategory
from apps.tickets.services import create_ticket_with_items


@pytest.mark.django_db
def test_role_dashboards_and_charts_api(client, super_admin_user, admin_user, technician_user):
    dept = Department.objects.create(code="RAD", name="Radiology")
    create_ticket_with_items(
        department=dept,
        reporter_name="Dr. Meenakshi Verma",
        priority=Priority.CRITICAL,
        items_data=[{"category": ProblemCategory.NETWORK, "description": "PACS workstation offline"}],
    )

    # Admin dashboard renders critical ticket and real counts
    client.force_login(admin_user)
    resp_admin = client.get(reverse("reports:dashboard"))
    assert resp_admin.status_code == 200
    assert b"Open Critical Tickets" in resp_admin.content
    assert b"Radiology" in resp_admin.content

    # Charts API
    api_resp = client.get(reverse("reports:api_dashboard_charts"))
    assert api_resp.status_code == 200
    payload = api_resp.json()
    assert "department" in payload
    assert "Radiology" in payload["department"]["labels"]

    # Technician dashboard loads and cannot access Reports Center or Charts API
    client.force_login(technician_user)
    assert client.get(reverse("reports:dashboard")).status_code == 200
    assert client.get(reverse("reports:center")).status_code == 403
    assert client.get(reverse("reports:api_dashboard_charts")).status_code == 403

    # Super Admin dashboard includes org stats
    client.force_login(super_admin_user)
    resp_sa = client.get(reverse("reports:dashboard"))
    assert resp_sa.status_code == 200
    assert b"SLA Compliance" in resp_sa.content


@pytest.mark.django_db
def test_excel_and_pdf_report_exports(client, admin_user):
    dept = Department.objects.create(code="ADMIN", name="Administration")
    ticket = create_ticket_with_items(
        department=dept,
        reporter_name="Kiran Deshmukh",
        items_data=[{"category": ProblemCategory.PRINTER, "description": "Scanner feed stuck"}],
    )
    client.force_login(admin_user)

    xlsx_resp = client.get(reverse("reports:center") + "?report_type=summary&export=xlsx")
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content))
    sheet = wb.active
    values = [cell.value for row in sheet.iter_rows() for cell in row if cell.value]
    assert ticket.ticket_number in values

    pdf_resp = client.get(reverse("reports:center") + "?report_type=department&export=pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp["Content-Type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF")
