import os
import secrets

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import Role
from apps.accounts.permissions import role_required
from apps.tickets.models import Ticket
from .forms import HolidayForm, SLAPolicyForm
from .models import Holiday, SLAPolicy
from .services import extend_ticket_sla


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def sla_policy_list(request):
    """View and configure SLA policies (Super Admin edits; Admin read-only)."""
    policies = SLAPolicy.objects.select_related("department").all()
    can_manage = request.user.is_super_admin
    form = SLAPolicyForm(request.POST or None) if can_manage else None

    if request.method == "POST" and can_manage and form.is_valid():
        policy = form.save()
        messages.success(request, f"SLA policy '{policy.name}' saved.")
        return redirect("sla:policies")

    return render(
        request,
        "sla/policy_list.html",
        {"policies": policies, "form": form, "can_manage": can_manage},
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def holiday_list(request):
    """Manage institutional holidays excluded from SLA calculations."""
    holidays = Holiday.objects.select_related("department").all()
    can_manage = request.user.is_super_admin
    form = HolidayForm(request.POST or None) if can_manage else None

    if request.method == "POST" and can_manage and form.is_valid():
        holiday = form.save()
        messages.success(request, f"Holiday '{holiday.name}' added.")
        return redirect("sla:holidays")

    return render(
        request,
        "sla/holiday_list.html",
        {"holidays": holidays, "form": form, "can_manage": can_manage},
    )


@require_POST
@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def extend_ticket_sla_view(request, ticket_id: int):
    """Extend SLA deadline for a ticket with mandatory reason."""
    ticket = get_object_or_404(Ticket, pk=ticket_id)
    hours_raw = request.POST.get("extended_working_hours", "0").strip()
    reason = request.POST.get("reason", "").strip()
    try:
        hours = float(hours_raw)
        extend_ticket_sla(ticket=ticket, extended_working_hours=hours, reason=reason, actor=request.user, request=request)
        messages.success(request, f"SLA deadline extended by {hours} working hours.")
    except (ValueError, ValidationError) as exc:
        msg = exc.message if hasattr(exc, "message") else ("; ".join(exc.messages) if hasattr(exc, "messages") else "Invalid hours value.")
        messages.error(request, msg)
    return redirect("tickets:detail", pk=ticket.pk)


def cron_sla_evaluate(request):
    """Cron endpoint for Vercel scheduled SLA & escalation checks."""
    expected = os.environ.get("CRON_SECRET", "")
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.removeprefix("Bearer ").strip() if auth_header.startswith("Bearer ") else ""
    if not expected or not token or not secrets.compare_digest(token, expected):
        return JsonResponse({"detail": "Unauthorized"}, status=401)

    from apps.escalations.services import evaluate_sla_and_escalations
    from apps.sla.tasks import auto_close_resolved_tickets

    summary = evaluate_sla_and_escalations()
    summary["auto_closed"] = auto_close_resolved_tickets()
    return JsonResponse(summary)
