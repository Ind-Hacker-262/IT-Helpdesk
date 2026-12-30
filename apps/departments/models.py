from django.conf import settings
from django.db import models

from apps.accounts.base import SoftDeleteModel


class Department(SoftDeleteModel):
    """Organizational unit (hospital ward, college department, admin office)."""

    code = models.CharField(max_length=24, unique=True)
    name = models.CharField(max_length=120, unique=True)
    location = models.CharField(max_length=120, blank=True)
    description = models.TextField(blank=True)
    head = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="headed_departments",
    )

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["is_active", "name"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"
