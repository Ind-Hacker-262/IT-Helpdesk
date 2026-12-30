from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.assignments.services import accept_assignment, assign_complaint_item, update_complaint_status
from apps.departments.models import Department
from apps.sla.tasks import auto_close_resolved_tickets
from apps.tickets.models import ProblemCategory, TicketStatus
from apps.tickets.services import create_ticket_with_items


@pytest.mark.django_db
def test_unauthenticated_blocked_from_all_sensitive_endpoints(client):
    protected_urls = [
        reverse("reports:dashboard"),
        reverse("reports:center"),
        reverse("accounts:user_list"),
        reverse("accounts:system_settings"),
        reverse("departments:list"),
        reverse("assets:device_list"),
        reverse("tickets:list"),
        reverse("assignments:workload"),
        reverse("sla:policies"),
        reverse("sla:holidays"),
        reverse("escalations:list"),
        reverse("notifications:list"),
        reverse("audit:list"),
    ]
    for url in protected_urls:
        resp = client.get(url)
        assert resp.status_code == 302
        assert "/login/" in resp["Location"]

    assert client.get(reverse("reports:api_dashboard_charts")).status_code == 403


@pytest.mark.django_db
def test_technician_cannot_access_admin_endpoints_or_unassigned_tickets(client, admin_user, technician_user):
    dept = Department.objects.create(code="OPD2", name="OPD Block 2")
    ticket = create_ticket_with_items(
        department=dept,
        reporter_name="Dr. Asha Verma",
        items_data=[{"category": ProblemCategory.HARDWARE, "description": "Keyboard unresponsive"}],
    )

    client.force_login(technician_user)
    forbidden_urls = [
        reverse("departments:create"),
        reverse("assets:device_create"),
        reverse("assignments:workload"),
        reverse("sla:policies"),
        reverse("sla:holidays"),
        reverse("escalations:list"),
        reverse("reports:center"),
        reverse("audit:list"),
        reverse("accounts:user_list"),
        reverse("accounts:system_settings"),
        reverse("tickets:detail", args=[ticket.pk]),
    ]
    for url in forbidden_urls:
        assert client.get(url).status_code == 403


@pytest.mark.django_db
def test_on_hold_pauses_sla_and_auto_close_task(admin_user, technician_user):
    dept = Department.objects.create(code="SURG", name="Surgery")
    ticket = create_ticket_with_items(
        department=dept,
        reporter_name="Dr. Vivek Kulkarni",
        items_data=[{"category": ProblemCategory.NETWORK, "description": "Switch port down"}],
    )
    item = ticket.items.get()
    assign_complaint_item(item=item, technician=technician_user, assigned_by=admin_user)
    accept_assignment(item=item, technician=technician_user)
    update_complaint_status(item=item, target_status=TicketStatus.IN_PROGRESS, actor=technician_user)

    due_before = ticket.resolution_due_at
    update_complaint_status(
        item=item,
        target_status=TicketStatus.ON_HOLD,
        actor=technician_user,
        reason="Waiting for SFP transceiver",
    )
    ticket.refresh_from_db()
    ticket.on_hold_started_at = timezone.now() - timedelta(hours=3)
    ticket.save(update_fields=["on_hold_started_at"])

    update_complaint_status(item=item, target_status=TicketStatus.IN_PROGRESS, actor=technician_user)
    ticket.refresh_from_db()
    assert ticket.resolution_due_at > due_before

    # Resolve and simulate age past auto-close threshold
    update_complaint_status(
        item=item,
        target_status=TicketStatus.RESOLVED,
        actor=technician_user,
        resolution_details="Installed spare SFP module.",
    )
    ticket.refresh_from_db()
    ticket.resolved_at = timezone.now() - timedelta(days=6)
    ticket.save(update_fields=["resolved_at"])

    closed_count = auto_close_resolved_tickets()
    assert closed_count == 1
    ticket.refresh_from_db()
    assert ticket.overall_status == TicketStatus.CLOSED
