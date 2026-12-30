from django.conf import settings
from django.db import models

from apps.tickets.models import ComplaintItem, Ticket


class NotificationChannel:
    IN_APP = "IN_APP"
    EMAIL = "EMAIL"
    SMS = "SMS"

    CHOICES = [
        (IN_APP, "In-App"),
        (EMAIL, "Email"),
        (SMS, "SMS"),
    ]


class Notification(models.Model):
    """In-app notification record (extensible to Email/SMS channels)."""

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="notifications",
    )
    complaint_item = models.ForeignKey(
        ComplaintItem,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="notifications",
    )
    event_type = models.CharField(max_length=64, db_index=True)
    title = models.CharField(max_length=180)
    message = models.TextField()
    channel = models.CharField(
        max_length=16,
        choices=NotificationChannel.CHOICES,
        default=NotificationChannel.IN_APP,
    )
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["recipient", "is_read", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.recipient}: {self.title}"
