from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "target_model", "target_id", "actor_identifier", "ip_address")
    list_filter = ("action", "target_model", "created_at")
    search_fields = ("actor_identifier", "target_id", "summary")
    readonly_fields = (
        "actor",
        "actor_identifier",
        "action",
        "target_model",
        "target_id",
        "summary",
        "changes",
        "ip_address",
        "user_agent",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
