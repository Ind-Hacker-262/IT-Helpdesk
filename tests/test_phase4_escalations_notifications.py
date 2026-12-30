from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.assignments.services import assign_complaint_item
from apps.departments.models import Department
from apps.escalations.models import Escalation
from apps.escalations.services import escalate_ticket_manually, evaluate_sla_and_escalations
from apps.notifications.models import Notification
from apps.tickets.models import Priority, ProblemCategory, TicketStatus
from apps.tickets.services import create_ticket_with_items


@pytest.mark.django_db
def test_notifications_created_and_mark_read(client, admin_user, technician_user, seeded_roles):
    dept = Department.objects.create(code="ACC", name="Accounts")
    ticket = create_ticket_with_items(
        department=dept,
        reporter_name="Ramesh Gupta",
        items_data=[{"category": ProblemCategory.SOFTWARE, "description": "Tally ERP license error"}],
    )
    assert Notification.objects.filter(recipient=admin_user, event_type="TICKET_CREATED", ticket=ticket).exists()

    item = ticket.items.get()
    assign_complaint_item(item=item, technician=technician_user, assigned_by=admin_user)
    tech_notif = Notification.objects.get(recipient=technician_user, event_type="TECHNICIAN_ASSIGNED")
    assert tech_notif.is_read is False

    client.force_login(technician_user)
    resp = client.post(reverse("notifications:mark_read", args=[tech_notif.pk]))
    assert resp.status_code == 302
    tech_notif.refresh_from_db()
    assert tech_notif.is_read is True


@pytest.mark.django_db
def test_automatic_and_manual_escalation(super_admin_user, admin_user, seeded_roles):
    dept = Department.objects.create(code="EXAM", name="Examination Department")
    ticket = create_ticket_with_items(
        department=dept,
        reporter_name="Prof. Sunita Rao",
        priority=Priority.HIGH,
        items_data=[{"category": ProblemCategory.PRINTER, "description": "OMR scanner offline"}],
    )
    # Simulate overdue ticket past resolution_due_at
    ticket.resolution_due_at = timezone.now() - timedelta(hours=2)
    ticket.save(update_fields=["resolution_due_at"])

    summary = evaluate_sla_and_escalations()
    assert summary["overdue"] == 1
    assert summary["escalated"] == 1

    ticket.refresh_from_db()
    assert ticket.is_overdue is True
    assert ticket.is_escalated is True
    assert ticket.overall_status == TicketStatus.ESCALATED
    assert Escalation.objects.filter(ticket=ticket, escalation_type=Escalation.TYPE_AUTO).exists()
    assert Notification.objects.filter(recipient=super_admin_user, event_type="TICKET_ESCALATED").exists()

    # Manual level 2 escalation
    esc2 = escalate_ticket_manually(
        ticket=ticket,
        escalated_to=super_admin_user,
        level=2,
        reason="Exam starts in 3 hours",
        actor=admin_user,
    )
    ticket.refresh_from_db()
    assert esc2.level == 2
    assert ticket.escalation_level == 2
