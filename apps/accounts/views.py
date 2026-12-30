from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.audit.models import AuditLog
from apps.audit.services import get_client_ip, log_audit
from .forms import LoginForm, SystemSettingsForm, UserCreateForm, UserUpdateForm
from .models import Role, SystemSetting, User
from .permissions import role_required
from .services import (
    create_user_account,
    save_system_settings,
    toggle_user_active,
    update_user_account,
)


def login_view(request):
    """Authenticate staff/admin/technician accounts."""
    if request.user.is_authenticated:
        return redirect("accounts:dashboard_redirect")

    form = LoginForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        if user.role is None:
            form.add_error(None, "Account has no assigned system role. Contact an administrator.")
        else:
            login(request, user)
            ip_addr = get_client_ip(request)
            user.last_login_ip = ip_addr
            user.save(update_fields=["last_login_ip"])
            log_audit(
                action="USER_LOGIN",
                target_model="User",
                target_id=user.pk,
                summary=f"Signed in as '{user.username}'",
                actor=user,
                request=request,
            )
            next_url = request.POST.get("next") or request.GET.get("next")
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect("accounts:dashboard_redirect")

    return render(request, "accounts/login.html", {"form": form})


@require_POST
@login_required
def logout_view(request):
    """Sign out the authenticated user via POST."""
    log_audit(
        action="USER_LOGOUT",
        target_model="User",
        target_id=request.user.pk,
        summary=f"Signed out '{request.user.username}'",
        actor=request.user,
        request=request,
    )
    logout(request)
    return redirect("accounts:login")


@login_required
def dashboard_redirect(request):
    """Render the role-appropriate operational dashboard."""
    user = request.user
    if not user.role:
        raise PermissionDenied("No role assigned to this account.")
    from apps.reports.views import dashboard_view

    return dashboard_view(request)


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def user_list(request):
    """List users. Super Admin sees all roles; Admin sees Technicians only."""
    qs = User.objects.select_related("role").all()
    if request.user.is_admin_role:
        qs = qs.filter(role__code=Role.TECHNICIAN)

    role_filter = request.GET.get("role", "").strip()
    query = request.GET.get("q", "").strip()
    if role_filter and request.user.is_super_admin:
        qs = qs.filter(role__code=role_filter)
    if query:
        qs = qs.filter(
            Q(username__icontains=query)
            | Q(full_name__icontains=query)
            | Q(email__icontains=query)
        )

    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "accounts/user_list.html",
        {
            "page_obj": page_obj,
            "roles": Role.objects.all() if request.user.is_super_admin else [],
            "filters": {"role": role_filter, "q": query},
        },
    )


@role_required(Role.SUPER_ADMIN)
def user_create(request):
    """Create a new Super Admin, Admin, or Technician account."""
    form = UserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = {
            "username": form.cleaned_data["username"],
            "full_name": form.cleaned_data["full_name"],
            "email": form.cleaned_data["email"],
            "phone": form.cleaned_data["phone"],
            "role": form.cleaned_data["role"],
            "department": form.cleaned_data.get("department"),
            "is_active": form.cleaned_data["is_active"],
            "password": form.cleaned_data["password"],
        }
        user = create_user_account(data=data, actor=request.user, request=request)
        messages.success(request, f"Account '{user.username}' created.")
        return redirect("accounts:user_list")

    return render(request, "accounts/user_form.html", {"form": form, "is_edit": False})


@role_required(Role.SUPER_ADMIN)
def user_edit(request, pk):
    """Edit an existing user account."""
    target_user = get_object_or_404(User, pk=pk)
    form = UserUpdateForm(request.POST or None, instance=target_user)
    if request.method == "POST" and form.is_valid():
        data = {
            "full_name": form.cleaned_data["full_name"],
            "email": form.cleaned_data["email"],
            "phone": form.cleaned_data["phone"],
            "role": form.cleaned_data["role"],
            "department": form.cleaned_data.get("department"),
            "is_active": form.cleaned_data["is_active"],
        }
        if form.cleaned_data.get("password"):
            data["password"] = form.cleaned_data["password"]
        update_user_account(user=target_user, data=data, actor=request.user, request=request)
        messages.success(request, f"Account '{target_user.username}' updated.")
        return redirect("accounts:user_list")

    return render(
        request,
        "accounts/user_form.html",
        {"form": form, "is_edit": True, "target_user": target_user},
    )


@require_POST
@role_required(Role.SUPER_ADMIN)
def user_toggle_active(request, pk):
    """Activate or deactivate a user account (self-deactivation blocked)."""
    target_user = get_object_or_404(User, pk=pk)
    if target_user.pk == request.user.pk:
        messages.error(request, "You cannot deactivate your own active account.")
        return redirect("accounts:user_list")
    toggle_user_active(user=target_user, actor=request.user, request=request)
    state_label = "activated" if target_user.is_active else "deactivated"
    messages.success(request, f"Account '{target_user.username}' {state_label}.")
    return redirect("accounts:user_list")


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def system_settings_view(request):
    """View or update system configuration. Only Super Admin may save changes."""
    initial = {
        "organization_name": SystemSetting.get_value("organization_name", "IT Help Desk"),
        "working_days": [str(d) for d in SystemSetting.get_value("working_days", [0, 1, 2, 3, 4, 5])],
        "work_start_time": SystemSetting.get_value("work_start_time", "09:00"),
        "work_end_time": SystemSetting.get_value("work_end_time", "17:00"),
        "default_sla_resolution_days": SystemSetting.get_value("default_sla_resolution_days", 7),
        "default_sla_response_hours": SystemSetting.get_value("default_sla_response_hours", 4),
        "sla_pause_on_hold": SystemSetting.get_value("sla_pause_on_hold", True),
        "auto_close_resolved_days": SystemSetting.get_value("auto_close_resolved_days", 5),
        "reopen_window_days": SystemSetting.get_value("reopen_window_days", 7),
        "enable_general_helpdesk_fallback": SystemSetting.get_value("enable_general_helpdesk_fallback", True),
        "max_attachment_size_mb": SystemSetting.get_value("max_attachment_size_mb", 5),
        "max_attachments_per_ticket": SystemSetting.get_value("max_attachments_per_ticket", 5),
    }
    can_edit = request.user.is_super_admin

    if request.method == "POST":
        if not can_edit:
            raise PermissionDenied("Only Super Admins can modify system settings.")
        form = SystemSettingsForm(request.POST)
        if form.is_valid():
            save_system_settings(
                cleaned_data=form.to_settings_dict(),
                actor=request.user,
                request=request,
            )
            messages.success(request, "System settings saved.")
            return redirect("accounts:system_settings")
    else:
        form = SystemSettingsForm(initial=initial)

    if not can_edit:
        for field in form.fields.values():
            field.disabled = True

    return render(
        request,
        "accounts/system_settings.html",
        {"form": form, "can_edit": can_edit},
    )
