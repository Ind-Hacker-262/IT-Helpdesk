from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.accounts.base import SoftDeleteModel, TimeStampedModel
from apps.departments.models import Department


class DeviceCategory(TimeStampedModel):
    """Configurable IT asset category."""

    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "Device categories"

    def __str__(self) -> str:
        return self.name


class Device(SoftDeleteModel):
    """Registered IT device with unique asset identifier and QR code."""

    STATUS_ACTIVE = "ACTIVE"
    STATUS_INACTIVE = "INACTIVE"
    STATUS_MAINTENANCE = "MAINTENANCE"
    STATUS_RETIRED = "RETIRED"

    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_INACTIVE, "Inactive"),
        (STATUS_MAINTENANCE, "Under Maintenance"),
        (STATUS_RETIRED, "Retired"),
    ]

    asset_id = models.CharField(max_length=40, unique=True, db_index=True)
    name = models.CharField(max_length=150)
    category = models.ForeignKey(
        DeviceCategory,
        on_delete=models.PROTECT,
        related_name="devices",
    )
    manufacturer = models.CharField(max_length=100, blank=True)
    model_name = models.CharField(max_length=100, blank=True)
    serial_number = models.CharField(max_length=100, unique=True, null=True, blank=True)
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="devices",
    )
    location = models.CharField(max_length=150)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    purchase_date = models.DateField(null=True, blank=True)
    warranty_expiry = models.DateField(null=True, blank=True)
    warranty_details = models.TextField(blank=True)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_ACTIVE,
        db_index=True,
    )

    class Meta:
        ordering = ["asset_id"]
        indexes = [
            models.Index(fields=["department", "status"]),
            models.Index(fields=["category", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.asset_id} - {self.name}"

    @property
    def is_operational(self) -> bool:
        return self.is_active and self.status == self.STATUS_ACTIVE

    @property
    def active_qr(self):
        return self.qr_codes.filter(is_active=True).first()


class QRCode(models.Model):
    """Versioned QR code mapping a revocable token to a device."""

    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="qr_codes")
    token = models.CharField(max_length=64, unique=True, db_index=True)
    version = models.PositiveIntegerField(default=1)
    image = models.ImageField(upload_to="qr_codes/")
    is_active = models.BooleanField(default=True, db_index=True)
    generated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="generated_qr_codes",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(
                fields=["device"],
                condition=Q(is_active=True),
                name="uq_active_qr_per_device",
            )
        ]

    def __str__(self) -> str:
        return f"{self.device.asset_id} v{self.version}"

    def get_scan_url(self) -> str:
        base = settings.SITE_BASE_URL.rstrip("/")
        return f"{base}/report/{self.device.asset_id}/?t={self.token}"
