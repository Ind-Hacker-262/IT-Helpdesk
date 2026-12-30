from django.utils import timezone

from apps.accounts.models import Role, User
from .models import Notification, NotificationChannel


def dispatch_notifications(*, recipients, event_type: str, title: str, message: str, ticket=None, complaint_item=None) -> list[Notification]:
    """Create in-app notifications for unique active recipients."""
    seen_ids = set()
    created = []
    for user in recipients:
        if user is None or not user.is_active or user.pk in seen_ids:
            continue
        seen_ids.add(user.pk)
        created.append(
            Notification(
                recipient=user,
                ticket=ticket,
                complaint_item=complaint_item,
                event_type=event_type,
                title=title[:180],
                message=message,
                channel=NotificationChannel.IN_APP,
            )
        )
    if created:
        return Notification.objects.bulk_create(created)
    return []


def _admin_recipients():
    return list(User.objects.filter(role__code__in=[Role.SUPER_ADMIN, Role.ADMIN], is_active=True))


def notify_ticket_created(ticket):
    dispatch_notifications(
        recipients=_admin_recipients(),
        event_type="TICKET_CREATED",
        title=f"New ticket {ticket.ticket_number}",
        message=f"{ticket.reporter_name} submitted a {ticket.get_priority_display()} ticket for {ticket.department.name}.",
        ticket=ticket,
    )


def notify_technician_assigned(item, technician):
    dispatch_notifications(
        recipients=[technician],
        event_type="TECHNICIAN_ASSIGNED",
        title=f"Assigned {item.ticket.ticket_number} #{item.item_number}",
        message=f"You have been assigned complaint #{item.item_number} ({item.get_category_display()}) in {item.ticket.department.name}.",
        ticket=item.ticket,
        complaint_item=item,
    )


def notify_assignment_response(item, technician, *, accepted: bool, reason: str = ""):
    event = "ASSIGNMENT_ACCEPTED" if accepted else "ASSIGNMENT_REJECTED"
    verb = "accepted" if accepted else "rejected"
    msg = f"{technician.full_name or technician.username} {verb} {item.ticket.ticket_number} #{item.item_number}."
    if reason:
        msg = f"{msg} Reason: {reason}"
    dispatch_notifications(
        recipients=_admin_recipients(),
        event_type=event,
        title=f"Assignment {verb}: {item.ticket.ticket_number} #{item.item_number}",
        message=msg,
        ticket=item.ticket,
        complaint_item=item,
    )


def notify_status_changed(item, previous_status: str, new_status: str):
    event = "COMPLAINT_RESOLVED" if new_status == "RESOLVED" else "STATUS_CHANGED"
    dispatch_notifications(
        recipients=_admin_recipients(),
        event_type=event,
        title=f"{item.ticket.ticket_number} #{item.item_number}: {new_status}",
        message=f"Status changed from {previous_status} to {new_status}.",
        ticket=item.ticket,
        complaint_item=item,
    )


def notify_complaint_reopened(ticket, item):
    recipients = _admin_recipients()
    if item.assigned_technician:
        recipients.append(item.assigned_technician)
    dispatch_notifications(
        recipients=recipients,
        event_type="COMPLAINT_REOPENED",
        title=f"Reopened {ticket.ticket_number} #{item.item_number}",
        message=f"Staff reopened complaint #{item.item_number} for {ticket.department.name}.",
        ticket=ticket,
        complaint_item=item,
    )


def notify_sla_approaching(ticket):
    recipients = _admin_recipients()
    for item in ticket.items.select_related("assigned_technician"):
        if item.assigned_technician:
            recipients.append(item.assigned_technician)
    dispatch_notifications(
        recipients=recipients,
        event_type="SLA_APPROACHING",
        title=f"SLA approaching: {ticket.ticket_number}",
        message=f"Ticket {ticket.ticket_number} is approaching its resolution deadline.",
        ticket=ticket,
    )


def notify_sla_overdue(ticket):
    recipients = _admin_recipients()
    for item in ticket.items.select_related("assigned_technician"):
        if item.assigned_technician:
            recipients.append(item.assigned_technician)
    dispatch_notifications(
        recipients=recipients,
        event_type="SLA_OVERDUE",
        title=f"SLA overdue: {ticket.ticket_number}",
        message=f"Ticket {ticket.ticket_number} has exceeded its resolution deadline.",
        ticket=ticket,
    )


def notify_ticket_escalated(escalation):
    recipients = _admin_recipients() + [escalation.escalated_to]
    dispatch_notifications(
        recipients=recipients,
        event_type="TICKET_ESCALATED",
        title=f"Escalated L{escalation.level}: {escalation.ticket.ticket_number}",
        message=f"Escalated to {escalation.escalated_to.full_name or escalation.escalated_to.username}: {escalation.reason}",
        ticket=escalation.ticket,
        complaint_item=escalation.complaint_item,
    )


def mark_notification_read(notification: Notification) -> Notification:
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=["is_read", "read_at"])
    return notification
