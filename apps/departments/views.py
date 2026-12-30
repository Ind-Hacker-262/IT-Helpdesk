from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import Role
from apps.accounts.permissions import role_required
from .forms import DepartmentForm
from .models import Department
from .services import create_department, toggle_department_active, update_department


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.TECHNICIAN)
def department_list(request):
    """List departments with search and active status filter."""
    qs = Department.objects.select_related("head").all()
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()

    if query:
        qs = qs.filter(Q(name__icontains=query) | Q(code__icontains=query) | Q(location__icontains=query))
    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "inactive":
        qs = qs.filter(is_active=False)

    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    can_manage = request.user.has_perm_code("departments.manage")
    return render(
        request,
        "departments/department_list.html",
        {
            "page_obj": page_obj,
            "can_manage": can_manage,
            "filters": {"q": query, "status": status},
        },
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def department_create(request):
    """Create a new department."""
    form = DepartmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        dept = create_department(data=form.cleaned_data, actor=request.user, request=request)
        messages.success(request, f"Department '{dept.name}' created.")
        return redirect("departments:detail", pk=dept.pk)
    return render(request, "departments/department_form.html", {"form": form, "is_edit": False})


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def department_edit(request, pk):
    """Edit an existing department."""
    dept = get_object_or_404(Department, pk=pk)
    form = DepartmentForm(request.POST or None, instance=dept)
    if request.method == "POST" and form.is_valid():
        update_department(dept=dept, data=form.cleaned_data, actor=request.user, request=request)
        messages.success(request, f"Department '{dept.name}' updated.")
        return redirect("departments:detail", pk=dept.pk)
    return render(request, "departments/department_form.html", {"form": form, "is_edit": True, "dept": dept})


@require_POST
@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def department_toggle_active(request, pk):
    """Activate or deactivate a department."""
    dept = get_object_or_404(Department, pk=pk)
    toggle_department_active(dept=dept, actor=request.user, request=request)
    state = "activated" if dept.is_active else "deactivated"
    messages.success(request, f"Department '{dept.name}' {state}.")
    return redirect("departments:list")


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.TECHNICIAN)
def department_detail(request, pk):
    """View department details, devices, complaints, and statistics."""
    dept = get_object_or_404(Department.objects.select_related("head"), pk=pk)
    can_manage = request.user.has_perm_code("departments.manage")

    devices = dept.devices.select_related("category").all() if hasattr(dept, "devices") else []
    tickets = dept.tickets.select_related("device").all()[:20] if hasattr(dept, "tickets") else []

    stats = {
        "total_devices": dept.devices.count() if hasattr(dept, "devices") else 0,
        "active_devices": dept.devices.filter(status="ACTIVE").count() if hasattr(dept, "devices") else 0,
        "total_tickets": dept.tickets.count() if hasattr(dept, "tickets") else 0,
        "open_tickets": (
            dept.tickets.exclude(overall_status__in=["RESOLVED", "CLOSED"]).count()
            if hasattr(dept, "tickets")
            else 0
        ),
    }

    return render(
        request,
        "departments/department_detail.html",
        {
            "dept": dept,
            "devices": devices,
            "tickets": tickets,
            "stats": stats,
            "can_manage": can_manage,
        },
    )
