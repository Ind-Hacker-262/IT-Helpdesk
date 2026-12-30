from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.audit.services import log_audit
from apps.notifications.services import (
    notify_sla_approaching,
    notify_sla_overdue,
    notify_ticket_escalated,
)
from apps.sla.services import is_sla_approaching
from apps.tickets.models import Ticket, TicketStatus, TicketStatusHistory
from .models import Escalation, EscalationRule


@transaction.atomic
def create_escalation(
    *,
    ticket: Ticket,
    escalation_type: str,
    level: int,
    reason: str,
    escalated_to: User,
    triggered_by: User | None = None,
    complaint_item=None,
    rule: EscalationRule | None = None,
    request=None,
) -> Escalation:
    """Create an Escalation record, update ticket escalation state, log history & audit, and notify."""
    if not reason or not reason.strip():
        raise ValidationError("Escalation reason is required.")

    esc = Escalation.objects.create(
        ticket=ticket,
        complaint_item=complaint_item,
        rule=rule,
        escalation_type=escalation_type,
        level=level,
        reason=reason.strip(),
        escalated_to=escalated_to,
        triggered_by=triggered_by,
    )

    prev_status = ticket.overall_status
    ticket.is_escalated = True
    ticket.escalation_level = max(ticket.escalation_level, level)
    if prev_status not in (TicketStatus.RESOLVED, TicketStatus.CLOSED):
        ticket.overall_status = TicketStatus.ESCALATED
        TicketStatusHistory.objects.create(
            ticket=ticket,
            complaint_item=complaint_item,
            previous_status=prev_status,
            new_status=TicketStatus.ESCALATED,
            changed_by=triggered_by,
            changed_by_label=(triggered_by.full_name or triggered_by.username) if triggered_by else "System",
            reason=f"Escalated L{level}: {reason.strip()}",
        )
    ticket.save(update_fields=["is_escalated", "escalation_level", "overall_status", "updated_at"])

    log_audit(
        action="TICKET_ESCALATED",
        target_model="Ticket",
        target_id=ticket.pk,
        summary=f"Escalated {ticket.ticket_number} to level {level} ({escalation_type})",
        changes={"level": level, "type": escalation_type, "escalated_to": escalated_to.username, "reason": reason.strip()},
        actor=triggered_by,
        actor_identifier=(triggered_by.username if triggered_by else "system"),
        request=request,
    )

    notify_ticket_escalated(esc)
    return esc


def escalate_ticket_manually(*, ticket: Ticket, escalated_to: User, level: int, reason: str, actor: User, request=None) -> Escalation:
    """Manual escalation triggered by Admin or Super Admin."""
    if not actor.has_role(Role.SUPER_ADMIN, Role.ADMIN):
        raise PermissionDenied("Only administrators can escalate tickets.")
    return create_escalation(
        ticket=ticket,
        escalation_type=Escalation.TYPE_MANUAL,
        level=level,
        reason=reason,
        escalated_to=escalated_to,
        triggered_by=actor,
        request=request,
    )


def _resolve_rule_recipient(rule: EscalationRule) -> User | None:
    if rule.target_user and rule.target_user.is_active:
        return rule.target_user
    return User.objects.filter(role__code=rule.target_role, is_active=True).order_by("id").first()


def evaluate_sla_and_escalations(now=None) -> dict:
    """Periodic check for SLA warnings, overdue flags, and automatic escalation rules."""
    now = now or timezone.now()
    open_tickets = Ticket.objects.exclude(
        overall_status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED]
    ).select_related("department")

    warned = 0
    overdue_marked = 0
    escalations_created = 0
    rules = list(EscalationRule.objects.filter(is_active=True).select_related("target_user"))

    for ticket in open_tickets:
        if not ticket.sla_warning_sent and is_sla_approaching(ticket, now=now):
            ticket.sla_warning_sent = True
            ticket.save(update_fields=["sla_warning_sent"])
            notify_sla_approaching(ticket)
            warned += 1

        if ticket.resolution_due_at and now > ticket.resolution_due_at:
            if not ticket.is_overdue:
                ticket.is_overdue = True
                ticket.save(update_fields=["is_overdue"])
                notify_sla_overdue(ticket)
                overdue_marked += 1

            overdue_hours = (now - ticket.resolution_due_at).total_seconds() / 3600.0
            for rule in rules:
                if rule.trigger_type != EscalationRule.TRIGGER_SLA_BREACH:
                    continue
                if rule.priority and rule.priority != ticket.priority:
                    continue
                if overdue_hours < rule.threshold_hours:
                    continue
                if Escalation.objects.filter(ticket=ticket, rule=rule).exists():
                    continue
                recipient = _resolve_rule_recipient(rule)
                if recipient is None:
                    continue
                create_escalation(
                    ticket=ticket,
                    escalation_type=Escalation.TYPE_AUTO,
                    level=rule.level,
                    reason=f"Automatic escalation ({rule.name}): SLA overdue by {overdue_hours:.1f}h.",
                    escalated_to=recipient,
                    rule=rule,
                )
                escalations_created += 1

        # Unassigned threshold check
        if ticket.overall_status == TicketStatus.NEW:
            age_hours = (now - ticket.created_at).total_seconds() / 3600.0
            for rule in rules:
                if rule.trigger_type != EscalationRule.TRIGGER_UNASSIGNED:
                    continue
                if rule.priority and rule.priority != ticket.priority:
                    continue
                if age_hours < rule.threshold_hours:
                    continue
                if Escalation.objects.filter(ticket=ticket, rule=rule).exists():
                    continue
                recipient = _resolve_rule_recipient(rule)
                if recipient is None:
                    continue
                create_escalation(
                    ticket=ticket,
                    escalation_type=Escalation.TYPE_AUTO,
                    level=rule.level,
                    reason=f"Automatic escalation ({rule.name}): unassigned for {age_hours:.1f}h.",
                    escalated_to=recipient,
                    rule=rule,
                )
                escalations_created += 1

    return {"warned": warned, "overdue": overdue_marked, "escalated": escalations_created}
