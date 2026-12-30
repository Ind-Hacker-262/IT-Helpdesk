from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.audit.services import log_audit
from apps.tickets.models import ComplaintItem, TicketStatus, TicketStatusHistory
from apps.tickets.services import sync_ticket_overall_status
from .models import AssignmentStatus, TechnicianAssignment

ALLOWED_ITEM_TRANSITIONS = {
    TicketStatus.NEW: {TicketStatus.ASSIGNED, TicketStatus.ESCALATED},
    TicketStatus.ASSIGNED: {TicketStatus.ACCEPTED, TicketStatus.NEW, TicketStatus.ASSIGNED, TicketStatus.ESCALATED},
    TicketStatus.ACCEPTED: {TicketStatus.IN_PROGRESS, TicketStatus.ASSIGNED, TicketStatus.ESCALATED},
    TicketStatus.IN_PROGRESS: {TicketStatus.ON_HOLD, TicketStatus.RESOLVED, TicketStatus.ASSIGNED, TicketStatus.ESCALATED},
    TicketStatus.ON_HOLD: {TicketStatus.IN_PROGRESS, TicketStatus.ASSIGNED, TicketStatus.ESCALATED},
    TicketStatus.RESOLVED: {TicketStatus.CLOSED, TicketStatus.REOPENED},
    TicketStatus.CLOSED: {TicketStatus.REOPENED},
    TicketStatus.REOPENED: {TicketStatus.ASSIGNED, TicketStatus.IN_PROGRESS, TicketStatus.ESCALATED},
    TicketStatus.ESCALATED: {TicketStatus.ASSIGNED, TicketStatus.IN_PROGRESS, TicketStatus.RESOLVED},
}


def validate_transition(current_status: str, target_status: str) -> None:
    """Enforce server-side status workflow transitions."""
    allowed = ALLOWED_ITEM_TRANSITIONS.get(current_status, set())
    if target_status not in allowed:
        raise ValidationError(f"Invalid status transition from '{current_status}' to '{target_status}'.")


def _ensure_assigned_technician_or_admin(item: ComplaintItem, actor: User) -> None:
    if actor.has_role(Role.SUPER_ADMIN, Role.ADMIN):
        return
    if actor.is_technician and item.assigned_technician_id == actor.pk:
        return
    raise PermissionDenied("You are not authorized to modify this complaint item.")


@transaction.atomic
def assign_complaint_item(
    *,
    item: ComplaintItem,
    technician: User,
    assigned_by: User,
    deadline_at=None,
    reason: str = "",
    request=None,
) -> TechnicianAssignment:
    """Assign or reassign a complaint item to an active technician."""
    if not assigned_by.has_role(Role.SUPER_ADMIN, Role.ADMIN):
        raise PermissionDenied("Only administrators can assign technicians.")
    if not technician.is_technician or not technician.is_active:
        raise ValidationError("Target user must be an active technician.")

    validate_transition(item.status, TicketStatus.ASSIGNED)

    previous_status = item.status
    is_reassignment = item.assigned_technician_id is not None and item.assigned_technician_id != technician.pk

    TechnicianAssignment.objects.filter(complaint_item=item, is_current=True).update(
        is_current=False,
        status=AssignmentStatus.REASSIGNED,
    )

    assignment = TechnicianAssignment.objects.create(
        complaint_item=item,
        technician=technician,
        assigned_by=assigned_by,
        deadline_at=deadline_at,
        status=AssignmentStatus.PENDING,
        is_current=True,
    )

    item.assigned_technician = technician
    item.status = TicketStatus.ASSIGNED
    item.save(update_fields=["assigned_technician", "status", "updated_at"])

    TicketStatusHistory.objects.create(
        ticket=item.ticket,
        complaint_item=item,
        previous_status=previous_status,
        new_status=TicketStatus.ASSIGNED,
        changed_by=assigned_by,
        changed_by_label=assigned_by.full_name or assigned_by.username,
        reason=reason or f"Assigned to {technician.full_name or technician.username}.",
    )

    sync_ticket_overall_status(
        item.ticket,
        actor=assigned_by,
        actor_label=assigned_by.full_name or assigned_by.username,
        reason=f"Item #{item.item_number} assigned.",
    )

    log_audit(
        action="COMPLAINT_REASSIGNED" if is_reassignment else "COMPLAINT_ASSIGNED",
        target_model="ComplaintItem",
        target_id=item.pk,
        summary=f"Assigned {item.ticket.ticket_number} #{item.item_number} to {technician.username}",
        changes={"technician": technician.username, "deadline_at": str(deadline_at) if deadline_at else None},
        actor=assigned_by,
        request=request,
    )

    try:
        from apps.notifications.services import notify_technician_assigned

        notify_technician_assigned(item, technician)
    except ImportError:
        pass

    return assignment


@transaction.atomic
def bulk_assign_items(*, ticket, item_ids: list[int], technician: User, assigned_by: User, deadline_at=None, request=None) -> int:
    """Assign multiple complaint items under a ticket in one transaction."""
    items = ComplaintItem.objects.filter(ticket=ticket, pk__in=item_ids)
    count = 0
    for item in items:
        assign_complaint_item(
            item=item,
            technician=technician,
            assigned_by=assigned_by,
            deadline_at=deadline_at,
            request=request,
        )
        count += 1
    return count


@transaction.atomic
def accept_assignment(*, item: ComplaintItem, technician: User, request=None) -> ComplaintItem:
    """Technician accepts a pending assignment."""
    if item.assigned_technician_id != technician.pk:
        raise PermissionDenied("Only the assigned technician can accept this assignment.")
    validate_transition(item.status, TicketStatus.ACCEPTED)

    prev = item.status
    item.status = TicketStatus.ACCEPTED
    item.save(update_fields=["status", "updated_at"])

    TechnicianAssignment.objects.filter(complaint_item=item, is_current=True).update(
        status=AssignmentStatus.ACCEPTED,
        responded_at=timezone.now(),
    )

    TicketStatusHistory.objects.create(
        ticket=item.ticket,
        complaint_item=item,
        previous_status=prev,
        new_status=TicketStatus.ACCEPTED,
        changed_by=technician,
        changed_by_label=technician.full_name or technician.username,
        reason="Assignment accepted.",
    )
    sync_ticket_overall_status(
        item.ticket,
        actor=technician,
        actor_label=technician.full_name or technician.username,
        reason="Assignment accepted.",
    )
    log_audit(
        action="ASSIGNMENT_ACCEPTED",
        target_model="ComplaintItem",
        target_id=item.pk,
        summary=f"{technician.username} accepted {item.ticket.ticket_number} #{item.item_number}",
        actor=technician,
        request=request,
    )
    try:
        from apps.notifications.services import notify_assignment_response

        notify_assignment_response(item, technician, accepted=True)
    except ImportError:
        pass
    return item


@transaction.atomic
def reject_assignment(*, item: ComplaintItem, technician: User, reason: str, request=None) -> ComplaintItem:
    """Technician rejects an assignment with a mandatory reason."""
    if item.assigned_technician_id != technician.pk:
        raise PermissionDenied("Only the assigned technician can reject this assignment.")
    if not reason or not reason.strip():
        raise ValidationError("A rejection reason is mandatory.")
    validate_transition(item.status, TicketStatus.NEW)

    prev = item.status
    TechnicianAssignment.objects.filter(complaint_item=item, is_current=True).update(
        status=AssignmentStatus.REJECTED,
        rejection_reason=reason.strip(),
        responded_at=timezone.now(),
        is_current=False,
    )

    item.assigned_technician = None
    item.status = TicketStatus.NEW
    item.save(update_fields=["assigned_technician", "status", "updated_at"])

    TicketStatusHistory.objects.create(
        ticket=item.ticket,
        complaint_item=item,
        previous_status=prev,
        new_status=TicketStatus.NEW,
        changed_by=technician,
        changed_by_label=technician.full_name or technician.username,
        reason=f"Rejected: {reason.strip()}",
    )
    sync_ticket_overall_status(
        item.ticket,
        actor=technician,
        actor_label=technician.full_name or technician.username,
        reason=f"Assignment rejected: {reason.strip()}",
    )
    log_audit(
        action="ASSIGNMENT_REJECTED",
        target_model="ComplaintItem",
        target_id=item.pk,
        summary=f"{technician.username} rejected {item.ticket.ticket_number} #{item.item_number}",
        changes={"reason": reason.strip()},
        actor=technician,
        request=request,
    )
    try:
        from apps.notifications.services import notify_assignment_response

        notify_assignment_response(item, technician, accepted=False, reason=reason.strip())
    except ImportError:
        pass
    return item


@transaction.atomic
def update_complaint_status(
    *,
    item: ComplaintItem,
    target_status: str,
    actor: User,
    reason: str = "",
    work_notes: str = "",
    resolution_details: str = "",
    request=None,
) -> ComplaintItem:
    """Transition an assigned complaint item through troubleshooting, on-hold, or resolved."""
    _ensure_assigned_technician_or_admin(item, actor)
    validate_transition(item.status, target_status)

    if target_status == TicketStatus.ON_HOLD and not (reason and reason.strip()):
        raise ValidationError("A reason is mandatory when placing a complaint on hold.")
    if target_status == TicketStatus.RESOLVED and not (resolution_details and resolution_details.strip()):
        raise ValidationError("Resolution details are mandatory when marking a complaint resolved.")

    prev = item.status
    item.status = target_status
    if work_notes and work_notes.strip():
        timestamp = timezone.localtime().strftime("%Y-%m-%d %H:%M")
        note_line = f"[{timestamp} - {actor.full_name or actor.username}] {work_notes.strip()}"
        item.work_notes = f"{item.work_notes}\n{note_line}".strip()

    now = timezone.now()
    if target_status == TicketStatus.IN_PROGRESS and item.ticket.first_responded_at is None:
        item.ticket.first_responded_at = now
        item.ticket.save(update_fields=["first_responded_at"])

    if target_status == TicketStatus.RESOLVED:
        item.resolution_details = resolution_details.strip()
        item.resolved_at = now
        TechnicianAssignment.objects.filter(complaint_item=item, is_current=True).update(
            status=AssignmentStatus.COMPLETED
        )

    item.save()

    TicketStatusHistory.objects.create(
        ticket=item.ticket,
        complaint_item=item,
        previous_status=prev,
        new_status=target_status,
        changed_by=actor,
        changed_by_label=actor.full_name or actor.username,
        reason=reason.strip() or (resolution_details.strip() if target_status == TicketStatus.RESOLVED else ""),
    )

    sync_ticket_overall_status(
        item.ticket,
        actor=actor,
        actor_label=actor.full_name or actor.username,
        reason=f"Item #{item.item_number} -> {target_status}",
    )

    log_audit(
        action="COMPLAINT_STATUS_CHANGED",
        target_model="ComplaintItem",
        target_id=item.pk,
        summary=f"{item.ticket.ticket_number} #{item.item_number}: {prev} -> {target_status}",
        changes={"previous": prev, "new": target_status, "reason": reason.strip()},
        actor=actor,
        request=request,
    )

    try:
        from apps.notifications.services import notify_status_changed

        notify_status_changed(item, prev, target_status)
    except ImportError:
        pass

    return item
