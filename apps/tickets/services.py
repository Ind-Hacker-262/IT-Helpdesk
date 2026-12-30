import hashlib
import io
import os
import secrets
import threading
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from PIL import Image, UnidentifiedImageError

from apps.accounts.models import SystemSetting
from apps.audit.services import get_client_ip, log_audit
from .models import (
    Attachment,
    Comment,
    ComplaintItem,
    Priority,
    Ticket,
    TicketCounter,
    TicketStatus,
    TicketStatusHistory,
)

ALLOWED_UPLOAD_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".pdf", ".txt", ".log"}


def validate_uploaded_files(files: list) -> None:
    """Enforce extension whitelist, file count, size cap, and content signature checks."""
    if not files:
        return
    max_count = int(SystemSetting.get_value("max_attachments_per_ticket", 5))
    max_mb = int(SystemSetting.get_value("max_attachment_size_mb", 5))
    max_bytes = max_mb * 1024 * 1024

    if len(files) > max_count:
        raise ValidationError(f"Maximum {max_count} attachments allowed per submission.")

    total_bytes = sum(getattr(f, "size", 0) for f in files)
    if os.environ.get("VERCEL") and total_bytes > int(3.8 * 1024 * 1024):
        raise ValidationError("Total attachment size exceeds 3.8 MB limit.")

    for f in files:
        ext = os.path.splitext(f.name or "")[1].lower()
        if ext not in ALLOWED_UPLOAD_EXTENSIONS:
            raise ValidationError(f"File type '{ext or 'unknown'}' is not permitted.")
        if f.size > max_bytes:
            raise ValidationError(f"File '{f.name}' exceeds {max_mb} MB limit.")

        pos = f.tell() if hasattr(f, "tell") else 0
        raw = f.read()
        if hasattr(f, "seek"):
            f.seek(pos)

        if ext in {".jpg", ".jpeg", ".png", ".webp"}:
            try:
                img = Image.open(io.BytesIO(raw))
                img.verify()
            except (UnidentifiedImageError, OSError) as exc:
                raise ValidationError(f"File '{f.name}' is not a valid image.") from exc
        elif ext == ".pdf":
            if not raw.startswith(b"%PDF-"):
                raise ValidationError(f"File '{f.name}' is not a valid PDF document.")


_SQLITE_COUNTER_LOCK = threading.RLock()


def _increment_yearly_counter(year: int) -> str:
    try:
        counter = TicketCounter.objects.select_for_update().get(year=year)
    except TicketCounter.DoesNotExist:
        try:
            counter = TicketCounter.objects.create(year=year, last_number=0)
            counter = TicketCounter.objects.select_for_update().get(year=year)
        except IntegrityError:
            counter = TicketCounter.objects.select_for_update().get(year=year)

    counter.last_number += 1
    counter.save(update_fields=["last_number"])
    return f"TKT-{year}-{counter.last_number:06d}"


def generate_ticket_number() -> str:
    """Generate sequential yearly TKT-YYYY-NNNNNN under row-level transaction lock."""
    year = timezone.localdate().year
    # SQLite ignores SELECT FOR UPDATE; serialize threads locally while Postgres uses row locks.
    if connection.vendor == "sqlite":
        with _SQLITE_COUNTER_LOCK:
            return _increment_yearly_counter(year)
    return _increment_yearly_counter(year)


def sync_ticket_overall_status(ticket: Ticket, *, actor=None, actor_label: str = "System", reason: str = "") -> str:
    """Recompute main Ticket status from child ComplaintItem statuses."""
    statuses = list(ticket.items.values_list("status", flat=True))
    if not statuses:
        return ticket.overall_status

    previous = ticket.overall_status
    status_set = set(statuses)

    if status_set == {TicketStatus.CLOSED}:
        new_status = TicketStatus.CLOSED
        if not ticket.closed_at:
            ticket.closed_at = timezone.now()
    elif status_set.issubset({TicketStatus.RESOLVED, TicketStatus.CLOSED}):
        new_status = TicketStatus.RESOLVED
        if not ticket.resolved_at:
            ticket.resolved_at = timezone.now()
    elif TicketStatus.ESCALATED in status_set:
        new_status = TicketStatus.ESCALATED
    elif TicketStatus.REOPENED in status_set:
        new_status = TicketStatus.REOPENED
        ticket.resolved_at = None
        ticket.closed_at = None
    elif TicketStatus.IN_PROGRESS in status_set:
        new_status = TicketStatus.IN_PROGRESS
    elif all(s in {TicketStatus.ON_HOLD, TicketStatus.RESOLVED, TicketStatus.CLOSED} for s in statuses) and TicketStatus.ON_HOLD in status_set:
        new_status = TicketStatus.ON_HOLD
    elif TicketStatus.ACCEPTED in status_set:
        new_status = TicketStatus.ACCEPTED
    elif TicketStatus.ASSIGNED in status_set:
        new_status = TicketStatus.ASSIGNED
    else:
        new_status = TicketStatus.NEW

    # Track on-hold SLA pause window on ticket
    if new_status == TicketStatus.ON_HOLD and not ticket.on_hold_started_at:
        ticket.on_hold_started_at = timezone.now()
    elif previous == TicketStatus.ON_HOLD and new_status != TicketStatus.ON_HOLD and ticket.on_hold_started_at:
        if SystemSetting.get_value("sla_pause_on_hold", True) and ticket.resolution_due_at:
            paused_delta = timezone.now() - ticket.on_hold_started_at
            ticket.resolution_due_at = ticket.resolution_due_at + paused_delta
        ticket.on_hold_started_at = None

    if new_status != previous:
        ticket.overall_status = new_status
        TicketStatusHistory.objects.create(
            ticket=ticket,
            complaint_item=None,
            previous_status=previous,
            new_status=new_status,
            changed_by=actor,
            changed_by_label=actor_label,
            reason=reason or "Updated from complaint item status.",
        )

    ticket.save()
    return ticket.overall_status


def _default_sla_deadlines(now):
    """Fallback working-day SLA calculation until Phase 4 SLA calculator is wired."""
    try:
        from apps.sla.services import apply_sla_to_ticket  # noqa: F401
        return None
    except ImportError:
        res_days = int(SystemSetting.get_value("default_sla_resolution_days", 7))
        resp_hours = int(SystemSetting.get_value("default_sla_response_hours", 4))
        working_days = set(SystemSetting.get_value("working_days", [0, 1, 2, 3, 4, 5]))
        cur = now
        added = 0
        while added < res_days:
            cur += timedelta(days=1)
            if cur.weekday() in working_days:
                added += 1
        return now + timedelta(hours=resp_hours), cur


def create_ticket_with_items(
    *,
    department,
    device=None,
    reporter_name: str,
    reporter_phone: str = "",
    reporter_email: str = "",
    priority: str = Priority.MEDIUM,
    items_data: list[dict],
    files: list | None = None,
    is_general_fallback: bool = False,
    request=None,
    actor=None,
) -> Ticket:
    """Atomically create a Ticket, multiple ComplaintItems, Attachments, History, and AuditLog."""
    if connection.vendor == "sqlite":
        with _SQLITE_COUNTER_LOCK:
            with transaction.atomic():
                return _create_ticket_with_items_impl(
                    department=department,
                    device=device,
                    reporter_name=reporter_name,
                    reporter_phone=reporter_phone,
                    reporter_email=reporter_email,
                    priority=priority,
                    items_data=items_data,
                    files=files,
                    is_general_fallback=is_general_fallback,
                    request=request,
                    actor=actor,
                )
    with transaction.atomic():
        return _create_ticket_with_items_impl(
            department=department,
            device=device,
            reporter_name=reporter_name,
            reporter_phone=reporter_phone,
            reporter_email=reporter_email,
            priority=priority,
            items_data=items_data,
            files=files,
            is_general_fallback=is_general_fallback,
            request=request,
            actor=actor,
        )


def _create_ticket_with_items_impl(
    *,
    department,
    device=None,
    reporter_name: str,
    reporter_phone: str = "",
    reporter_email: str = "",
    priority: str = Priority.MEDIUM,
    items_data: list[dict],
    files: list | None = None,
    is_general_fallback: bool = False,
    request=None,
    actor=None,
) -> Ticket:
    if not items_data:
        raise ValidationError("At least one complaint item is required.")
    if device is not None and not device.is_operational:
        raise ValidationError("Cannot link a ticket to an inactive or retired device.")

    validate_uploaded_files(files or [])

    ticket_number = generate_ticket_number()
    tracking_token = secrets.token_urlsafe(32)
    now = timezone.now()
    sla_pair = _default_sla_deadlines(now)

    ticket = Ticket.objects.create(
        ticket_number=ticket_number,
        tracking_token=tracking_token,
        device=device,
        department=department,
        reporter_name=reporter_name.strip(),
        reporter_phone=reporter_phone.strip(),
        reporter_email=reporter_email.strip(),
        priority=priority,
        overall_status=TicketStatus.NEW,
        is_general_fallback=is_general_fallback,
        submitted_ip=get_client_ip(request),
        response_due_at=sla_pair[0] if sla_pair else None,
        resolution_due_at=sla_pair[1] if sla_pair else None,
    )

    # Wire Phase 4 SLA policy engine if available
    try:
        from apps.sla.services import apply_sla_to_ticket

        apply_sla_to_ticket(ticket)
    except ImportError:
        pass

    for idx, item in enumerate(items_data, start=1):
        ci = ComplaintItem.objects.create(
            ticket=ticket,
            item_number=idx,
            category=item["category"],
            description=item["description"].strip(),
            status=TicketStatus.NEW,
            priority=priority,
        )
        TicketStatusHistory.objects.create(
            ticket=ticket,
            complaint_item=ci,
            previous_status="",
            new_status=TicketStatus.NEW,
            changed_by=actor,
            changed_by_label=reporter_name.strip(),
            reason="Complaint submitted.",
        )

    TicketStatusHistory.objects.create(
        ticket=ticket,
        complaint_item=None,
        previous_status="",
        new_status=TicketStatus.NEW,
        changed_by=actor,
        changed_by_label=reporter_name.strip(),
        reason="Ticket created.",
    )

    use_db_blob = bool(os.environ.get("VERCEL"))
    for f in files or []:
        pos = f.tell() if hasattr(f, "tell") else 0
        raw_bytes = f.read()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        if hasattr(f, "seek"):
            f.seek(pos)
        att_kwargs = {
            "ticket": ticket,
            "uploaded_by": actor,
            "original_filename": (f.name or "attachment")[:255],
            "content_type": getattr(f, "content_type", "")[:100],
            "file_size": f.size,
            "sha256_hash": digest,
        }
        if use_db_blob:
            att_kwargs["file_data"] = raw_bytes
        else:
            att_kwargs["file"] = f
        Attachment.objects.create(**att_kwargs)

    log_audit(
        action="TICKET_CREATED",
        target_model="Ticket",
        target_id=ticket.pk,
        summary=f"Created {ticket.ticket_number} with {len(items_data)} complaint item(s)",
        changes={
            "ticket_number": ticket.ticket_number,
            "department": department.code,
            "device": device.asset_id if device else None,
            "items_count": len(items_data),
        },
        actor=actor,
        actor_identifier=reporter_name.strip(),
        request=request,
    )

    # Emit notifications if Phase 4 notifications app is installed
    try:
        from apps.notifications.services import notify_ticket_created

        notify_ticket_created(ticket)
    except ImportError:
        pass

    return ticket


@transaction.atomic
def update_ticket_priority(*, ticket: Ticket, new_priority: str, actor, reason: str = "", request=None) -> Ticket:
    """Authorized priority update on Ticket and open ComplaintItems."""
    old_priority = ticket.priority
    if old_priority == new_priority:
        return ticket
    ticket.priority = new_priority
    ticket.save(update_fields=["priority", "updated_at"])
    ticket.items.exclude(status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED]).update(priority=new_priority)
    log_audit(
        action="TICKET_PRIORITY_CHANGED",
        target_model="Ticket",
        target_id=ticket.pk,
        summary=f"Changed priority of {ticket.ticket_number} from {old_priority} to {new_priority}",
        changes={"priority": {"old": old_priority, "new": new_priority}, "reason": reason},
        actor=actor,
        request=request,
    )
    return ticket


@transaction.atomic
def confirm_ticket_resolution_by_staff(*, ticket: Ticket, request=None) -> Ticket:
    """Staff confirms resolution via tracking token, closing all resolved items."""
    resolved_items = list(ticket.items.filter(status=TicketStatus.RESOLVED))
    if not resolved_items:
        raise ValidationError("No resolved complaint items to confirm.")

    now = timezone.now()
    for item in resolved_items:
        item.status = TicketStatus.CLOSED
        item.closed_at = now
        item.save(update_fields=["status", "closed_at", "updated_at"])
        TicketStatusHistory.objects.create(
            ticket=ticket,
            complaint_item=item,
            previous_status=TicketStatus.RESOLVED,
            new_status=TicketStatus.CLOSED,
            changed_by=None,
            changed_by_label=ticket.reporter_name,
            reason="Resolution confirmed by staff.",
        )

    sync_ticket_overall_status(
        ticket,
        actor=None,
        actor_label=ticket.reporter_name,
        reason="Staff confirmed resolution.",
    )
    log_audit(
        action="TICKET_CONFIRMED_CLOSED",
        target_model="Ticket",
        target_id=ticket.pk,
        summary=f"Staff confirmed resolution for {ticket.ticket_number}",
        actor_identifier=ticket.reporter_name,
        request=request,
    )
    return ticket


@transaction.atomic
def reopen_complaint_item_by_staff(*, ticket: Ticket, item: ComplaintItem, reason: str, request=None) -> ComplaintItem:
    """Staff reopens a resolved or closed complaint item within the configured reopen window."""
    if item.status not in (TicketStatus.RESOLVED, TicketStatus.CLOSED):
        raise ValidationError("Only resolved or closed complaints can be reopened.")
    if not reason or not reason.strip():
        raise ValidationError("A reason is required to reopen a complaint.")

    window_days = int(SystemSetting.get_value("reopen_window_days", 7))
    ref_time = item.resolved_at or item.closed_at or item.updated_at
    if ref_time and (timezone.now() - ref_time) > timedelta(days=window_days):
        raise ValidationError(f"Reopen window of {window_days} days has expired.")

    prev = item.status
    item.status = TicketStatus.REOPENED
    item.reopened_count += 1
    item.closed_at = None
    item.save(update_fields=["status", "reopened_count", "closed_at", "updated_at"])

    TicketStatusHistory.objects.create(
        ticket=ticket,
        complaint_item=item,
        previous_status=prev,
        new_status=TicketStatus.REOPENED,
        changed_by=None,
        changed_by_label=ticket.reporter_name,
        reason=reason.strip(),
    )
    sync_ticket_overall_status(
        ticket,
        actor=None,
        actor_label=ticket.reporter_name,
        reason=f"Item #{item.item_number} reopened: {reason.strip()}",
    )
    log_audit(
        action="COMPLAINT_REOPENED",
        target_model="ComplaintItem",
        target_id=item.pk,
        summary=f"Reopened {ticket.ticket_number} item #{item.item_number}",
        changes={"reason": reason.strip()},
        actor_identifier=ticket.reporter_name,
        request=request,
    )
    try:
        from apps.notifications.services import notify_complaint_reopened

        notify_complaint_reopened(ticket, item)
    except ImportError:
        pass
    return item


@transaction.atomic
def add_ticket_comment(*, ticket: Ticket, body: str, author=None, author_name: str = "", is_internal: bool = False, complaint_item=None) -> Comment:
    """Add a public comment or internal technician work note."""
    if not body or not body.strip():
        raise ValidationError("Comment body cannot be empty.")
    name = author_name or (author.full_name or author.username if author else ticket.reporter_name)
    comment = Comment.objects.create(
        ticket=ticket,
        complaint_item=complaint_item,
        author=author,
        author_name=name[:150],
        body=body.strip(),
        is_internal=is_internal,
    )
    log_audit(
        action="WORK_NOTE_ADDED" if is_internal else "COMMENT_ADDED",
        target_model="Ticket",
        target_id=ticket.pk,
        summary=f"Added {'internal note' if is_internal else 'comment'} on {ticket.ticket_number}",
        actor=author,
        actor_identifier=name,
    )
    return comment
