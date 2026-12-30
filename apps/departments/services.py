from django.db import transaction

from apps.audit.services import log_audit
from .models import Department


@transaction.atomic
def create_department(*, data: dict, actor, request=None) -> Department:
    """Create a department and record an audit entry."""
    dept = Department.objects.create(**data)
    log_audit(
        action="DEPARTMENT_CREATED",
        target_model="Department",
        target_id=dept.pk,
        summary=f"Created department '{dept.name}' ({dept.code})",
        changes={"code": dept.code, "name": dept.name},
        actor=actor,
        request=request,
    )
    return dept


@transaction.atomic
def update_department(*, dept: Department, data: dict, actor, request=None) -> Department:
    """Update department attributes and log changed fields."""
    changes = {}
    for field, new_val in data.items():
        old_val = getattr(dept, field)
        if old_val != new_val:
            changes[field] = {
                "old": str(old_val) if old_val is not None else None,
                "new": str(new_val) if new_val is not None else None,
            }
            setattr(dept, field, new_val)
    dept.save()
    if changes:
        log_audit(
            action="DEPARTMENT_UPDATED",
            target_model="Department",
            target_id=dept.pk,
            summary=f"Updated department '{dept.name}'",
            changes=changes,
            actor=actor,
            request=request,
        )
    return dept


@transaction.atomic
def toggle_department_active(*, dept: Department, actor, request=None) -> Department:
    """Activate or deactivate a department using soft delete semantics."""
    previous = dept.is_active
    if previous:
        dept.soft_delete()
    else:
        dept.restore()
    log_audit(
        action="DEPARTMENT_STATUS_CHANGED",
        target_model="Department",
        target_id=dept.pk,
        summary=f"{'Activated' if dept.is_active else 'Deactivated'} department '{dept.name}'",
        changes={"is_active": {"old": previous, "new": dept.is_active}},
        actor=actor,
        request=request,
    )
    return dept
