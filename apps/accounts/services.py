from django.db import transaction

from apps.audit.services import log_audit
from .models import Permission, Role, RolePermission, SystemSetting, User

DEFAULT_SETTINGS = {
    "organization_name": ("IT Help Desk", "Organization display name"),
    "working_days": ([0, 1, 2, 3, 4, 5], "Working weekdays (0=Monday .. 6=Sunday)"),
    "work_start_time": ("09:00", "Business day start time (HH:MM)"),
    "work_end_time": ("17:00", "Business day end time (HH:MM)"),
    "default_sla_resolution_days": (7, "Default SLA resolution target in working days"),
    "default_sla_response_hours": (4, "Default SLA initial response target in working hours"),
    "sla_pause_on_hold": (True, "Pause SLA resolution clock while item is On Hold"),
    "auto_close_resolved_days": (5, "Working days before resolved tickets auto-close"),
    "reopen_window_days": (7, "Days after resolution during which staff can reopen"),
    "enable_general_helpdesk_fallback": (True, "Allow general complaint form on invalid QR scan"),
    "max_attachment_size_mb": (5, "Maximum upload size per attachment in MB"),
    "max_attachments_per_ticket": (5, "Maximum number of attachments per ticket"),
}

DEFAULT_PERMISSIONS = [
    ("accounts.manage_users", "Manage Users & Admins", "accounts"),
    ("accounts.view_technicians", "View Technicians", "accounts"),
    ("accounts.manage_settings", "Manage System Settings", "accounts"),
    ("accounts.view_settings", "View System Settings", "accounts"),
    ("departments.manage", "Manage Departments", "departments"),
    ("assets.manage", "Manage IT Devices & QR Codes", "assets"),
    ("tickets.view_all", "View All Tickets", "tickets"),
    ("tickets.assign", "Assign Technicians", "assignments"),
    ("tickets.work_assigned", "Work on Assigned Complaints", "assignments"),
    ("sla.manage_policies", "Manage SLA Policies & Holidays", "sla"),
    ("sla.extend", "Extend Ticket SLA", "sla"),
    ("escalations.manage_rules", "Manage Escalation Rules", "escalations"),
    ("escalations.trigger_manual", "Trigger Manual Escalation", "escalations"),
    ("reports.view", "View & Export Reports", "reports"),
    ("audit.view", "View Audit Logs", "audit"),
]

ROLE_PERMISSION_MAP = {
    Role.SUPER_ADMIN: [code for code, _, _ in DEFAULT_PERMISSIONS],
    Role.ADMIN: [
        "accounts.view_technicians",
        "accounts.view_settings",
        "departments.manage",
        "assets.manage",
        "tickets.view_all",
        "tickets.assign",
        "sla.extend",
        "escalations.trigger_manual",
        "reports.view",
    ],
    Role.TECHNICIAN: [
        "tickets.work_assigned",
    ],
}


@transaction.atomic
def seed_defaults():
    """Idempotently populate system roles, permissions, and operational settings."""
    roles_spec = [
        (Role.SUPER_ADMIN, "Super Admin", "Full system administration, policies, and audit access."),
        (Role.ADMIN, "Admin", "Operational management of departments, devices, tickets, and reports."),
        (Role.TECHNICIAN, "Technician", "Troubleshooting and resolution of assigned complaint items."),
    ]
    role_objs = {}
    for code, name, desc in roles_spec:
        role_obj, _ = Role.objects.get_or_create(
            code=code,
            defaults={"name": name, "description": desc, "is_system": True},
        )
        role_objs[code] = role_obj

    perm_objs = {}
    for code, name, module in DEFAULT_PERMISSIONS:
        perm_obj, _ = Permission.objects.get_or_create(
            code=code,
            defaults={"name": name, "module": module},
        )
        perm_objs[code] = perm_obj

    for role_code, perm_codes in ROLE_PERMISSION_MAP.items():
        role_obj = role_objs[role_code]
        for perm_code in perm_codes:
            RolePermission.objects.get_or_create(role=role_obj, permission=perm_objs[perm_code])

    for key, (val, desc) in DEFAULT_SETTINGS.items():
        SystemSetting.objects.get_or_create(
            key=key,
            defaults={"value": val, "description": desc},
        )

    from django.utils.text import slugify
    from apps.assets.models import DeviceCategory

    default_categories = [
        "Desktop Computers",
        "Laptops",
        "Printers",
        "Biometric Machines",
        "Network Switches",
        "Routers",
        "CCTV Cameras",
        "NVRs",
        "Servers",
        "Other IT Equipment",
    ]
    for name in default_categories:
        DeviceCategory.objects.get_or_create(
            slug=slugify(name),
            defaults={"name": name, "is_active": True},
        )

    from apps.sla.models import SLAPolicy

    SLAPolicy.objects.get_or_create(
        name="Default 7 Working Days",
        defaults={
            "response_hours": 4,
            "resolution_days": 7,
            "warning_threshold_pct": 75,
            "is_default": True,
            "is_active": True,
        },
    )

    from apps.escalations.models import EscalationRule

    EscalationRule.objects.get_or_create(
        name="Level 1 SLA Breach Escalation",
        defaults={
            "trigger_type": EscalationRule.TRIGGER_SLA_BREACH,
            "threshold_hours": 0,
            "level": 1,
            "target_role": Role.SUPER_ADMIN,
            "is_active": True,
        },
    )


@transaction.atomic
def ensure_default_admin(username: str = "admin", password: str = "admin") -> User | None:
    """Create initial admin account and starter department if requested via env/flag."""
    seed_defaults()
    super_admin_role = Role.objects.get(code=Role.SUPER_ADMIN)
    user = User.objects.filter(username=username).first()
    if user is None:
        user = User.objects.create_user(
            username=username,
            email="admin@helpdesk.local",
            password=password,
            full_name="System Administrator",
            role=super_admin_role,
            is_staff=True,
            is_superuser=True,
        )
    from apps.departments.models import Department

    if not Department.objects.exists():
        Department.objects.create(
            code="IT",
            name="IT Department",
            location="Main Block",
            head=user,
            is_active=True,
        )
    return user


@transaction.atomic
def create_user_account(*, data: dict, actor: User | None, request=None) -> User:
    """Create a user account with hashed password and audit entry."""
    password = data.pop("password")
    user = User(**data)
    user.set_password(password)
    user.save()
    log_audit(
        action="USER_CREATED",
        target_model="User",
        target_id=user.pk,
        summary=f"Created account '{user.username}' ({user.role.name if user.role else 'No role'})",
        changes={"username": user.username, "role": user.role.code if user.role else None},
        actor=actor,
        request=request,
    )
    return user


@transaction.atomic
def update_user_account(*, user: User, data: dict, actor: User | None, request=None) -> User:
    """Update user profile/role and record field diffs in AuditLog."""
    password = data.pop("password", None)
    changes = {}
    for field, new_val in data.items():
        old_val = getattr(user, field)
        if old_val != new_val:
            changes[field] = {
                "old": getattr(old_val, "code", str(old_val)) if old_val is not None else None,
                "new": getattr(new_val, "code", str(new_val)) if new_val is not None else None,
            }
            setattr(user, field, new_val)
    if password:
        user.set_password(password)
        changes["password"] = {"old": "***", "new": "updated"}
    user.save()
    if changes:
        log_audit(
            action="USER_UPDATED",
            target_model="User",
            target_id=user.pk,
            summary=f"Updated account '{user.username}'",
            changes=changes,
            actor=actor,
            request=request,
        )
    return user


@transaction.atomic
def toggle_user_active(*, user: User, actor: User, request=None) -> User:
    """Activate or deactivate a user account."""
    previous = user.is_active
    user.is_active = not previous
    user.save(update_fields=["is_active", "updated_at"])
    log_audit(
        action="USER_STATUS_CHANGED",
        target_model="User",
        target_id=user.pk,
        summary=f"{'Activated' if user.is_active else 'Deactivated'} account '{user.username}'",
        changes={"is_active": {"old": previous, "new": user.is_active}},
        actor=actor,
        request=request,
    )
    return user


@transaction.atomic
def save_system_settings(*, cleaned_data: dict, actor: User, request=None) -> None:
    """Persist validated system settings and log modifications."""
    changes = {}
    for key, new_val in cleaned_data.items():
        old_val = SystemSetting.get_value(key)
        if old_val != new_val:
            SystemSetting.set_value(key, new_val, user=actor)
            changes[key] = {"old": old_val, "new": new_val}
    if changes:
        log_audit(
            action="SYSTEM_SETTINGS_UPDATED",
            target_model="SystemSetting",
            target_id="global",
            summary=f"Updated {len(changes)} system setting(s)",
            changes=changes,
            actor=actor,
            request=request,
        )
