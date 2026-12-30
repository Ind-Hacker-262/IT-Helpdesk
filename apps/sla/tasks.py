from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from apps.accounts.models import SystemSetting
from apps.audit.services import log_audit
from apps.escalations.services import evaluate_sla_and_escalations
from apps.tickets.models import Ticket, TicketStatus, TicketStatusHistory
from apps.tickets.services import sync_ticket_overall_status


@shared_task
def check_sla_and_escalations():
    """Periodic Celery Beat task for SLA warning/overdue detection and auto-escalation."""
    return evaluate_sla_and_escalations()


@shared_task
def auto_close_resolved_tickets():
    """Auto-close resolved tickets after configured working days without staff confirmation."""
    days = int(SystemSetting.get_value("auto_close_resolved_days", 5))
    cutoff = timezone.now() - timedelta(days=days)
    candidates = Ticket.objects.filter(
        overall_status=TicketStatus.RESOLVED,
        resolved_at__lte=cutoff,
    )
    closed_count = 0
    for ticket in candidates:
        now = timezone.now()
        for item in ticket.items.filter(status=TicketStatus.RESOLVED):
            item.status = TicketStatus.CLOSED
            item.closed_at = now
            item.save(update_fields=["status", "closed_at", "updated_at"])
            TicketStatusHistory.objects.create(
                ticket=ticket,
                complaint_item=item,
                previous_status=TicketStatus.RESOLVED,
                new_status=TicketStatus.CLOSED,
                changed_by=None,
                changed_by_label="System",
                reason=f"Auto-closed after {days} days without reopen.",
            )
        sync_ticket_overall_status(ticket, actor_label="System", reason="Auto-closed resolved ticket.")
        log_audit(
            action="TICKET_AUTO_CLOSED",
            target_model="Ticket",
            target_id=ticket.pk,
            summary=f"Auto-closed {ticket.ticket_number}",
            actor_identifier="system",
        )
        closed_count += 1
    return closed_count
