from datetime import time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import Role, SystemSetting
from apps.audit.services import log_audit
from .calculator import (
    _parse_hhmm,
    add_working_days,
    add_working_hours,
    working_seconds_between,
)
from .models import Holiday, SLAExtension, SLAPolicy


def load_calendar_config(department=None) -> dict:
    """Load working weekdays, shift hours, and active holiday dates."""
    working_days = set(int(d) for d in SystemSetting.get_value("working_days", [0, 1, 2, 3, 4, 5]))
    work_start = _parse_hhmm(SystemSetting.get_value("work_start_time", "09:00"), time(9, 0))
    work_end = _parse_hhmm(SystemSetting.get_value("work_end_time", "17:00"), time(17, 0))
    holiday_qs = Holiday.objects.filter(is_active=True)
    if department is not None:
        holiday_qs = holiday_qs.filter(Q(department__isnull=True) | Q(department=department))
    else:
        holiday_qs = holiday_qs.filter(department__isnull=True)
    holidays = set(holiday_qs.values_list("date", flat=True))
    return {
        "working_days": working_days,
        "work_start": work_start,
        "work_end": work_end,
        "holidays": holidays,
        "tz": ZoneInfo(settings.TIME_ZONE),
    }


def select_sla_policy(department, priority: str) -> SLAPolicy | None:
    """Resolve most specific active SLAPolicy for (department, priority)."""
    active = SLAPolicy.objects.filter(is_active=True)
    candidates = [
        active.filter(department=department, priority=priority).first(),
        active.filter(department__isnull=True, priority=priority).first(),
        active.filter(department=department, priority__isnull=True).first(),
        active.filter(is_default=True).first(),
    ]
    for policy in candidates:
        if policy is not None:
            return policy
    return None


def apply_sla_to_ticket(ticket) -> None:
    """Compute and assign response_due_at and resolution_due_at onto a Ticket."""
    policy = select_sla_policy(ticket.department, ticket.priority)
    cal = load_calendar_config(ticket.department)
    base_time = ticket.created_at or timezone.now()

    if policy is not None:
        response_hours = float(policy.response_hours)
        resolution_days = int(policy.resolution_days)
        ticket.sla_policy_id = policy.pk
    else:
        response_hours = float(SystemSetting.get_value("default_sla_response_hours", 4))
        resolution_days = int(SystemSetting.get_value("default_sla_resolution_days", 7))

    ticket.response_due_at = add_working_hours(base_time, response_hours, **cal)
    ticket.resolution_due_at = add_working_days(base_time, resolution_days, **cal)
    ticket.save(update_fields=["sla_policy_id", "response_due_at", "resolution_due_at"])


def is_sla_approaching(ticket, now=None) -> bool:
    """Return True if working time elapsed meets or exceeds policy warning threshold."""
    if not ticket.resolution_due_at or ticket.resolved_at or ticket.closed_at:
        return False
    now = now or timezone.now()
    if now >= ticket.resolution_due_at:
        return False

    cal = load_calendar_config(ticket.department)
    total_work = working_seconds_between(ticket.created_at, ticket.resolution_due_at, **cal)
    if total_work <= 0:
        return False
    elapsed_work = working_seconds_between(ticket.created_at, now, **cal)
    policy = SLAPolicy.objects.filter(pk=ticket.sla_policy_id).first() if ticket.sla_policy_id else None
    threshold_pct = policy.warning_threshold_pct if policy else 75
    return (elapsed_work / total_work) * 100 >= threshold_pct


@transaction.atomic
def extend_ticket_sla(*, ticket, extended_working_hours: float, reason: str, actor, request=None) -> SLAExtension:
    """Extend a ticket's resolution SLA deadline by working hours with mandatory justification."""
    if not actor.has_role(Role.SUPER_ADMIN, Role.ADMIN):
        raise PermissionDenied("Only administrators can extend SLA deadlines.")
    if not reason or not reason.strip():
        raise ValidationError("A reason is mandatory for SLA extensions.")
    if extended_working_hours <= 0:
        raise ValidationError("Extension hours must be greater than zero.")

    cal = load_calendar_config(ticket.department)
    prev_due = ticket.resolution_due_at or timezone.now()
    anchor = max(prev_due, timezone.now())
    new_due = add_working_hours(anchor, float(extended_working_hours), **cal)

    ext = SLAExtension.objects.create(
        ticket=ticket,
        previous_due_at=prev_due,
        new_due_at=new_due,
        extended_working_hours=extended_working_hours,
        reason=reason.strip(),
        approved_by=actor,
    )

    ticket.resolution_due_at = new_due
    if new_due > timezone.now():
        ticket.is_overdue = False
    ticket.save(update_fields=["resolution_due_at", "is_overdue", "updated_at"])

    log_audit(
        action="SLA_EXTENDED",
        target_model="Ticket",
        target_id=ticket.pk,
        summary=f"Extended SLA for {ticket.ticket_number} by {extended_working_hours} working hours",
        changes={"previous_due_at": str(prev_due), "new_due_at": str(new_due), "reason": reason.strip()},
        actor=actor,
        request=request,
    )
    return ext
