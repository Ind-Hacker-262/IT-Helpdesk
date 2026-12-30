from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.accounts.base import TimeStampedModel
from apps.departments.models import Department
from apps.tickets.models import Priority, Ticket


class SLAPolicy(TimeStampedModel):
    """Configurable SLA target policy by department and/or priority."""

    name = models.CharField(max_length=120, unique=True)
    department = models.ForeignKey(
        Department,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="sla_policies",
    )
    priority = models.CharField(
        max_length=16,
        choices=Priority.CHOICES,
        null=True,
        blank=True,
    )
    response_hours = models.DecimalField(max_digits=5, decimal_places=2, default=4)
    resolution_days = models.PositiveIntegerField(default=7)
    warning_threshold_pct = models.PositiveSmallIntegerField(default=75)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-is_default", "name"]
        verbose_name = "SLA Policy"
        verbose_name_plural = "SLA Policies"
        constraints = [
            models.UniqueConstraint(
                fields=["department", "priority"],
                condition=Q(is_active=True),
                name="uq_active_sla_dept_priority",
            )
        ]

    def __str__(self) -> str:
        return self.name


class Holiday(models.Model):
    """Configured public or institutional holiday excluded from SLA calculations."""

    date = models.DateField(db_index=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    department = models.ForeignKey(
        Department,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="holidays",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date"]
        constraints = [
            models.UniqueConstraint(fields=["date", "department"], name="uq_holiday_date_dept"),
        ]

    def __str__(self) -> str:
        scope = self.department.code if self.department else "ALL"
        return f"{self.date} - {self.name} ({scope})"


class SLAExtension(models.Model):
    """Authorized SLA deadline extension with mandatory justification."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="sla_extensions")
    previous_due_at = models.DateTimeField()
    new_due_at = models.DateTimeField()
    extended_working_hours = models.DecimalField(max_digits=6, decimal_places=2)
    reason = models.TextField()
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="approved_sla_extensions",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.ticket.ticket_number} +{self.extended_working_hours}h"
