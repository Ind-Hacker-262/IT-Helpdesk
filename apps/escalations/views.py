from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import Role, User
from apps.accounts.permissions import role_required
from apps.tickets.models import Ticket
from .forms import EscalationRuleForm
from .models import Escalation, EscalationRule
from .services import escalate_ticket_manually


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def escalation_list(request):
    """View escalation history and manage automatic escalation rules (Super Admin edits rules)."""
    escalations = Escalation.objects.select_related("ticket", "escalated_to", "triggered_by")[:50]
    rules = EscalationRule.objects.select_related("target_user").all()
    can_manage_rules = request.user.is_super_admin
    form = EscalationRuleForm(request.POST or None) if can_manage_rules else None

    if request.method == "POST" and can_manage_rules and form.is_valid():
        rule = form.save()
        messages.success(request, f"Escalation rule '{rule.name}' saved.")
        return redirect("escalations:list")

    return render(
        request,
        "escalations/escalation_list.html",
        {
            "escalations": escalations,
            "rules": rules,
            "form": form,
            "can_manage_rules": can_manage_rules,
        },
    )


@require_POST
@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def manual_escalate_view(request, ticket_id: int):
    """Manually escalate a ticket to a responsible Admin / Super Admin."""
    ticket = get_object_or_404(Ticket, pk=ticket_id)
    target_id = request.POST.get("escalated_to")
    level = int(request.POST.get("level", "1") or 1)
    reason = request.POST.get("reason", "").strip()
    recipient = get_object_or_404(User, pk=target_id)
    try:
        escalate_ticket_manually(
            ticket=ticket,
            escalated_to=recipient,
            level=level,
            reason=reason,
            actor=request.user,
            request=request,
        )
        messages.success(request, f"Ticket {ticket.ticket_number} escalated to level {level}.")
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
    return redirect("tickets:detail", pk=ticket.pk)
