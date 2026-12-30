from django.contrib import admin

from .models import Attachment, Comment, ComplaintItem, Ticket, TicketCounter, TicketStatusHistory


class ComplaintItemInline(admin.TabularInline):
    model = ComplaintItem
    extra = 0


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ("ticket_number", "department", "device", "reporter_name", "priority", "overall_status", "created_at")
    list_filter = ("overall_status", "priority", "department")
    search_fields = ("ticket_number", "reporter_name", "device__asset_id")
    inlines = [ComplaintItemInline]


admin.site.register(TicketCounter)
admin.site.register(TicketStatusHistory)
admin.site.register(Comment)
admin.site.register(Attachment)
