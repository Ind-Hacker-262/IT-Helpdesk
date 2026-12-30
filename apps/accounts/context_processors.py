from django.db.utils import OperationalError, ProgrammingError

from .models import SystemSetting


def navigation_context(request):
    """Expose organization name and clean boolean capability flags for templates."""
    user = getattr(request, "user", None)
    is_auth = bool(user and user.is_authenticated)
    try:
        org_name = SystemSetting.get_value("organization_name", "IT Help Desk")
    except (OperationalError, ProgrammingError):
        org_name = "IT Help Desk"

    try:
        from apps.notifications.models import Notification

        unread_notifications = (
            Notification.objects.filter(recipient=user, is_read=False).count() if is_auth else 0
        )
    except (OperationalError, ProgrammingError):
        unread_notifications = 0

    return {
        "org_name": org_name,
        "unread_notifications_count": unread_notifications,
        "nav_can_manage_users": is_auth and user.has_perm_code("accounts.manage_users"),
        "nav_can_view_technicians": is_auth and user.has_perm_code("accounts.view_technicians"),
        "nav_can_view_settings": is_auth and user.has_perm_code("accounts.view_settings"),
        "nav_can_view_audit": is_auth and user.has_perm_code("audit.view"),
        "nav_can_assign": is_auth and user.has_perm_code("tickets.assign"),
        "nav_is_technician": is_auth and user.is_technician,
        "nav_can_view_sla": is_auth and user.has_role("SUPER_ADMIN", "ADMIN"),
        "nav_can_view_reports": is_auth and user.has_perm_code("reports.view"),
    }
