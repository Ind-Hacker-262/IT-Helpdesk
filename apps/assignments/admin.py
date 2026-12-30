from django.contrib import admin

from .models import TechnicianAssignment


@admin.register(TechnicianAssignment)
class TechnicianAssignmentAdmin(admin.ModelAdmin):
    list_display = ("complaint_item", "technician", "assigned_by", "status", "is_current", "deadline_at")
    list_filter = ("status", "is_current")
