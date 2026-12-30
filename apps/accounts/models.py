from django.contrib.auth.models import AbstractUser
from django.db import models


class Role(models.Model):
    """Application role controlling access across modules."""

    SUPER_ADMIN = "SUPER_ADMIN"
    ADMIN = "ADMIN"
    TECHNICIAN = "TECHNICIAN"

    ROLE_CHOICES = [
        (SUPER_ADMIN, "Super Admin"),
        (ADMIN, "Admin"),
        (TECHNICIAN, "Technician"),
    ]

    code = models.CharField(max_length=32, unique=True, choices=ROLE_CHOICES)
    name = models.CharField(max_length=64)
    description = models.TextField(blank=True)
    is_system = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Permission(models.Model):
    """Granular domain permission assignable to roles."""

    code = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=128)
    module = models.CharField(max_length=64, db_index=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["module", "code"]

    def __str__(self) -> str:
        return f"{self.module}: {self.code}"


class RolePermission(models.Model):
    """Mapping between Role and Permission."""

    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="role_permissions")
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE, related_name="role_permissions")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="uq_role_permission"),
        ]

    def __str__(self) -> str:
        return f"{self.role.code} -> {self.permission.code}"


class User(AbstractUser):
    """Custom user account with explicit RBAC role assignment."""

    full_name = models.CharField(max_length=150)
    email = models.EmailField(unique=True, null=True, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="users",
    )
    department = models.ForeignKey(
        "departments.Department",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="members",
    )
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["full_name", "username"]
        indexes = [
            models.Index(fields=["role", "is_active"]),
        ]

    def __str__(self) -> str:
        return self.full_name or self.username

    @property
    def role_code(self) -> str | None:
        if self.role_id:
            return self.role.code
        return None

    def has_role(self, *role_codes: str) -> bool:
        if not self.is_authenticated or not self.is_active:
            return False
        return self.role_code in role_codes

    @property
    def is_super_admin(self) -> bool:
        return self.has_role(Role.SUPER_ADMIN)

    @property
    def is_admin_role(self) -> bool:
        return self.has_role(Role.ADMIN)

    @property
    def is_technician(self) -> bool:
        return self.has_role(Role.TECHNICIAN)

    def has_perm_code(self, perm_code: str) -> bool:
        if not self.is_authenticated or not self.is_active or not self.role_id:
            return False
        if self.role.code == Role.SUPER_ADMIN:
            return True
        return self.role.role_permissions.filter(permission__code=perm_code).exists()


class SystemSetting(models.Model):
    """Key-value configuration store for operational & SLA settings."""

    key = models.CharField(max_length=100, unique=True)
    value = models.JSONField(default=dict)
    description = models.CharField(max_length=255, blank=True)
    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_settings",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["key"]

    def __str__(self) -> str:
        return self.key

    @classmethod
    def get_value(cls, key: str, default=None):
        setting = cls.objects.filter(key=key).only("value").first()
        if setting is None:
            return default
        return setting.value

    @classmethod
    def set_value(cls, key: str, value, user=None, description: str = ""):
        obj, created = cls.objects.get_or_create(
            key=key,
            defaults={"value": value, "description": description, "updated_by": user},
        )
        if not created:
            obj.value = value
            if description:
                obj.description = description
            obj.updated_by = user
            obj.save(update_fields=["value", "description", "updated_by", "updated_at"])
        return obj
