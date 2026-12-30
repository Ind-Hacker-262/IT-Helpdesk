from django.conf import settings
from django.db import models

from apps.accounts.base import TimeStampedModel
from apps.tickets.models import ComplaintItem


class AssignmentStatus:
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    REASSIGNED = "REASSIGNED"
    COMPLETED = "COMPLETED"

    CHOICES = [
        (PENDING, "Pending Acceptance"),
        (ACCEPTED, "Accepted"),
        (REJECTED, "Rejected"),
        (REASSIGNED, "Reassigned"),
        (COMPLETED, "Completed"),
    ]


class TechnicianAssignment(TimeStampedModel):
    """Assignment record linking a ComplaintItem to a Technician with deadline and response tracking."""

    complaint_item = models.ForeignKey(
        ComplaintItem,
        on_delete=models.CASCADE,
        related_name="assignments",
    )
    technician = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="technician_assignments",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="issued_assignments",
    )
    deadline_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=AssignmentStatus.CHOICES,
        default=AssignmentStatus.PENDING,
        db_index=True,
    )
    rejection_reason = models.TextField(blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    is_current = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["technician", "is_current", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.complaint_item} -> {self.technician}"
