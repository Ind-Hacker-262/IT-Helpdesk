import os
import uuid

from django.conf import settings
from django.db import models

from apps.accounts.base import TimeStampedModel
from apps.assets.models import Device
from apps.departments.models import Department


class TicketStatus:
    NEW = "NEW"
    ASSIGNED = "ASSIGNED"
    ACCEPTED = "ACCEPTED"
    IN_PROGRESS = "IN_PROGRESS"
    ON_HOLD = "ON_HOLD"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"
    REOPENED = "REOPENED"
    ESCALATED = "ESCALATED"

    CHOICES = [
        (NEW, "New"),
        (ASSIGNED, "Assigned"),
        (ACCEPTED, "Accepted"),
        (IN_PROGRESS, "In Progress"),
        (ON_HOLD, "On Hold"),
        (RESOLVED, "Resolved"),
        (CLOSED, "Closed"),
        (REOPENED, "Reopened"),
        (ESCALATED, "Escalated"),
    ]

    OPEN_STATUSES = {NEW, ASSIGNED, ACCEPTED, IN_PROGRESS, ON_HOLD, REOPENED, ESCALATED}
    TERMINAL_STATUSES = {RESOLVED, CLOSED}


class Priority:
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

    CHOICES = [
        (LOW, "Low"),
        (MEDIUM, "Medium"),
        (HIGH, "High"),
        (CRITICAL, "Critical"),
    ]


class ProblemCategory:
    HARDWARE = "HARDWARE"
    SOFTWARE = "SOFTWARE"
    NETWORK = "NETWORK"
    PRINTER = "PRINTER"
    BIOMETRIC = "BIOMETRIC"
    CCTV = "CCTV"
    POWER = "POWER"
    ACCESS = "ACCESS"
    OTHER = "OTHER"

    CHOICES = [
        (HARDWARE, "Hardware Fault"),
        (SOFTWARE, "Software / OS Issue"),
        (NETWORK, "Network / Internet Connectivity"),
        (PRINTER, "Printer / Scanner Issue"),
        (BIOMETRIC, "Biometric Machine Issue"),
        (CCTV, "CCTV / NVR Issue"),
        (POWER, "Power / UPS Issue"),
        (ACCESS, "Account / Access Issue"),
        (OTHER, "Other IT Issue"),
    ]


class TicketCounter(models.Model):
    """Yearly sequential counter locked via SELECT FOR UPDATE for ticket numbers."""

    year = models.PositiveSmallIntegerField(primary_key=True)
    last_number = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"{self.year}: {self.last_number}"


class Ticket(TimeStampedModel):
    """Main helpdesk ticket grouping one or more individual complaint items."""

    ticket_number = models.CharField(max_length=24, unique=True, db_index=True)
    tracking_token = models.CharField(max_length=64, unique=True, db_index=True)
    device = models.ForeignKey(
        Device,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tickets",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="tickets",
    )
    reporter_name = models.CharField(max_length=150)
    reporter_phone = models.CharField(max_length=25, blank=True)
    reporter_email = models.EmailField(blank=True)
    priority = models.CharField(
        max_length=16,
        choices=Priority.CHOICES,
        default=Priority.MEDIUM,
        db_index=True,
    )
    overall_status = models.CharField(
        max_length=20,
        choices=TicketStatus.CHOICES,
        default=TicketStatus.NEW,
        db_index=True,
    )
    is_general_fallback = models.BooleanField(default=False)
    submitted_ip = models.GenericIPAddressField(null=True, blank=True)

    sla_policy_id = models.PositiveIntegerField(null=True, blank=True)
    response_due_at = models.DateTimeField(null=True, blank=True, db_index=True)
    resolution_due_at = models.DateTimeField(null=True, blank=True, db_index=True)
    first_responded_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    on_hold_started_at = models.DateTimeField(null=True, blank=True)
    is_overdue = models.BooleanField(default=False, db_index=True)
    is_escalated = models.BooleanField(default=False, db_index=True)
    escalation_level = models.PositiveSmallIntegerField(default=0)
    sla_warning_sent = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["overall_status", "priority"]),
            models.Index(fields=["department", "created_at"]),
        ]

    def __str__(self) -> str:
        return self.ticket_number

    @property
    def total_items_count(self) -> int:
        return self.items.count()

    @property
    def resolved_items_count(self) -> int:
        return self.items.filter(status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED]).count()

    @property
    def progress_percent(self) -> int:
        total = self.total_items_count
        if total == 0:
            return 0
        return int((self.resolved_items_count / total) * 100)


class ComplaintItem(TimeStampedModel):
    """Individual complaint item under a parent Ticket."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="items")
    item_number = models.PositiveSmallIntegerField()
    category = models.CharField(
        max_length=32,
        choices=ProblemCategory.CHOICES,
        default=ProblemCategory.OTHER,
    )
    description = models.TextField()
    status = models.CharField(
        max_length=20,
        choices=TicketStatus.CHOICES,
        default=TicketStatus.NEW,
        db_index=True,
    )
    priority = models.CharField(
        max_length=16,
        choices=Priority.CHOICES,
        default=Priority.MEDIUM,
    )
    assigned_technician = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_complaints",
    )
    work_notes = models.TextField(blank=True)
    resolution_details = models.TextField(blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    reopened_count = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["item_number"]
        constraints = [
            models.UniqueConstraint(fields=["ticket", "item_number"], name="uq_ticket_item_number"),
        ]
        indexes = [
            models.Index(fields=["assigned_technician", "status"]),
            models.Index(fields=["ticket", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.ticket.ticket_number} #{self.item_number}"


class TicketStatusHistory(models.Model):
    """Audit trail for every ticket or complaint item status transition."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="status_history")
    complaint_item = models.ForeignKey(
        ComplaintItem,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="status_history",
    )
    previous_status = models.CharField(max_length=20, blank=True)
    new_status = models.CharField(max_length=20)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ticket_status_changes",
    )
    changed_by_label = models.CharField(max_length=150)
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.ticket.ticket_number}: {self.previous_status} -> {self.new_status}"


class Comment(models.Model):
    """Public replies or internal technician work notes."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="comments")
    complaint_item = models.ForeignKey(
        ComplaintItem,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ticket_comments",
    )
    author_name = models.CharField(max_length=150)
    body = models.TextField()
    is_internal = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


def attachment_upload_path(instance, filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower()[:10]
    return f"ticket_attachments/{uuid.uuid4().hex}{ext}"


class Attachment(models.Model):
    """Validated file attachment stored with UUID filename."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="attachments")
    complaint_item = models.ForeignKey(
        ComplaintItem,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="attachments",
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_attachments",
    )
    file = models.FileField(upload_to=attachment_upload_path, blank=True)
    file_data = models.BinaryField(null=True, blank=True)
    original_filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100, blank=True)
    file_size = models.PositiveIntegerField(default=0)
    sha256_hash = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
