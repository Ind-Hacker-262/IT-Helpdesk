from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from apps.accounts.models import Role
from apps.accounts.permissions import role_required
from .models import AuditLog


@role_required(Role.SUPER_ADMIN)
def audit_log_list(request):
    """Read-only audit log explorer for Super Admin."""
    qs = AuditLog.objects.select_related("actor").all()

    action = request.GET.get("action", "").strip()
    target_model = request.GET.get("target_model", "").strip()
    query = request.GET.get("q", "").strip()

    if action:
        qs = qs.filter(action=action)
    if target_model:
        qs = qs.filter(target_model=target_model)
    if query:
        qs = qs.filter(
            Q(summary__icontains=query)
            | Q(actor_identifier__icontains=query)
            | Q(target_id__icontains=query)
        )

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    actions = AuditLog.objects.order_by("action").values_list("action", flat=True).distinct()
    models_list = AuditLog.objects.order_by("target_model").values_list("target_model", flat=True).distinct()

    return render(
        request,
        "audit/audit_log_list.html",
        {
            "page_obj": page_obj,
            "actions": actions,
            "models_list": models_list,
            "filters": {"action": action, "target_model": target_model, "q": query},
        },
    )
