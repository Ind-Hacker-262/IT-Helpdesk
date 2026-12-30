from django.conf import settings
from django.db import models


class ImmutableAuditQuerySet(models.QuerySet):
    """Prevent bulk update or delete operations on audit logs."""

    def update(self, **kwargs):
        raise PermissionError("Audit logs are immutable and cannot be updated.")

    def delete(self):
        raise PermissionError("Audit logs are immutable and cannot be deleted.")


class AuditLog(models.Model):
    """Append-only audit trail for security-sensitive and operational events."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    actor_identifier = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=64, db_index=True)
    target_model = models.CharField(max_length=64, db_index=True)
    target_id = models.CharField(max_length=64, blank=True, db_index=True)
    summary = models.CharField(max_length=255)
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = ImmutableAuditQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["target_model", "target_id"]),
            models.Index(fields=["action", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} | {self.action} | {self.target_model}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Audit logs are immutable and cannot be modified.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Audit logs are immutable and cannot be deleted.")
