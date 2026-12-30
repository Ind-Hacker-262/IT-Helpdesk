from django.conf import settings
from django.db import models

from apps.accounts.base import TimeStampedModel
from apps.accounts.models import Role
from apps.tickets.models import ComplaintItem, Priority, Ticket


class EscalationRule(TimeStampedModel):
    """Configurable rule controlling automatic ticket escalation."""

    TRIGGER_SLA_BREACH = "SLA_BREACH"
    TRIGGER_UNASSIGNED = "UNASSIGNED_HOURS"

    TRIGGER_CHOICES = [
        (TRIGGER_SLA_BREACH, "SLA Resolution Overdue"),
        (TRIGGER_UNASSIGNED, "Unassigned Beyond Threshold"),
    ]

    name = models.CharField(max_length=120, unique=True)
    priority = models.CharField(max_length=16, choices=Priority.CHOICES, null=True, blank=True)
    trigger_type = models.CharField(max_length=24, choices=TRIGGER_CHOICES, default=TRIGGER_SLA_BREACH)
    threshold_hours = models.PositiveIntegerField(default=0)
    level = models.PositiveSmallIntegerField(default=1)
    target_role = models.CharField(max_length=32, choices=Role.ROLE_CHOICES, default=Role.SUPER_ADMIN)
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="escalation_rule_targets",
    )
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["level", "name"]

    def __str__(self) -> str:
        return f"L{self.level} - {self.name}"


class Escalation(models.Model):
    """Recorded manual or automatic escalation event."""

    TYPE_AUTO = "AUTO"
    TYPE_MANUAL = "MANUAL"

    TYPE_CHOICES = [
        (TYPE_AUTO, "Automatic"),
        (TYPE_MANUAL, "Manual"),
    ]

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="escalations")
    complaint_item = models.ForeignKey(
        ComplaintItem,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="escalations",
    )
    rule = models.ForeignKey(
        EscalationRule,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="escalations",
    )
    escalation_type = models.CharField(max_length=16, choices=TYPE_CHOICES)
    level = models.PositiveSmallIntegerField(default=1)
    reason = models.TextField()
    escalated_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="received_escalations",
    )
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="triggered_escalations",
    )
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.ticket.ticket_number} L{self.level} ({self.escalation_type})"
