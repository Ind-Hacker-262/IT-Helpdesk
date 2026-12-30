from django.contrib import admin

from .models import Device, DeviceCategory, QRCode


@admin.register(DeviceCategory)
class DeviceCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active")


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("asset_id", "name", "category", "department", "status", "is_active")
    list_filter = ("status", "category", "department")
    search_fields = ("asset_id", "name", "serial_number")


@admin.register(QRCode)
class QRCodeAdmin(admin.ModelAdmin):
    list_display = ("device", "version", "is_active", "created_at", "revoked_at")
    list_filter = ("is_active",)
