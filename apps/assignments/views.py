from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from apps.accounts.models import Role, User
from apps.accounts.permissions import role_required
from apps.tickets.models import ComplaintItem, Ticket, TicketStatus
from .models import TechnicianAssignment
from .services import (
    accept_assignment,
    assign_complaint_item,
    bulk_assign_items,
    reject_assignment,
    update_complaint_status,
)


@role_required(Role.TECHNICIAN, Role.SUPER_ADMIN, Role.ADMIN)
def my_assignments(request):
    """Technician queue of assigned complaint items and personal history."""
    status_filter = request.GET.get("status", "").strip()
    if request.user.is_technician:
        qs = ComplaintItem.objects.filter(assigned_technician=request.user)
    else:
        qs = ComplaintItem.objects.filter(assigned_technician__isnull=False)

    qs = qs.select_related("ticket", "ticket__department", "ticket__device", "assigned_technician")
    if status_filter:
        qs = qs.filter(status=status_filter)

    return render(
        request,
        "assignments/my_assignments.html",
        {
            "items": qs.order_by("-updated_at")[:100],
            "status_choices": TicketStatus.CHOICES,
            "status_filter": status_filter,
        },
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def workload_overview(request):
    """Technician workload summary and recent assignment history."""
    technicians = (
        User.objects.filter(role__code=Role.TECHNICIAN, is_active=True)
        .annotate(
            pending_count=Count("assigned_complaints", filter=Q(assigned_complaints__status=TicketStatus.ASSIGNED)),
            active_count=Count(
                "assigned_complaints",
                filter=Q(assigned_complaints__status__in=[TicketStatus.ACCEPTED, TicketStatus.IN_PROGRESS]),
            ),
            on_hold_count=Count("assigned_complaints", filter=Q(assigned_complaints__status=TicketStatus.ON_HOLD)),
            resolved_count=Count(
                "assigned_complaints",
                filter=Q(assigned_complaints__status__in=[TicketStatus.RESOLVED, TicketStatus.CLOSED]),
            ),
        )
        .order_by("full_name", "username")
    )
    history = TechnicianAssignment.objects.select_related(
        "complaint_item", "complaint_item__ticket", "technician", "assigned_by"
    )[:30]
    return render(
        request,
        "assignments/workload.html",
        {"technicians": technicians, "history": history},
    )


@require_POST
@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def assign_item_view(request, item_id: int):
    """Assign or reassign a single complaint item."""
    item = get_object_or_404(ComplaintItem.objects.select_related("ticket"), pk=item_id)
    tech_id = request.POST.get("technician_id")
    technician = get_object_or_404(User, pk=tech_id)
    deadline_raw = request.POST.get("deadline_at", "").strip()
    deadline_at = parse_datetime(deadline_raw) if deadline_raw else None
    try:
        assign_complaint_item(
            item=item,
            technician=technician,
            assigned_by=request.user,
            deadline_at=deadline_at,
            request=request,
        )
        messages.success(request, f"Item #{item.item_number} assigned to {technician.full_name or technician.username}.")
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
    return redirect("tickets:detail", pk=item.ticket_id)


@require_POST
@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def bulk_assign_view(request, ticket_id: int):
    """Bulk-assign selected complaint items under a ticket."""
    ticket = get_object_or_404(Ticket, pk=ticket_id)
    item_ids = [int(i) for i in request.POST.getlist("item_ids") if i.isdigit()]
    tech_id = request.POST.get("technician_id")
    if not item_ids or not tech_id:
        messages.error(request, "Select at least one complaint item and a technician.")
        return redirect("tickets:detail", pk=ticket.pk)

    technician = get_object_or_404(User, pk=tech_id)
    deadline_raw = request.POST.get("deadline_at", "").strip()
    deadline_at = parse_datetime(deadline_raw) if deadline_raw else None
    try:
        count = bulk_assign_items(
            ticket=ticket,
            item_ids=item_ids,
            technician=technician,
            assigned_by=request.user,
            deadline_at=deadline_at,
            request=request,
        )
        messages.success(request, f"Assigned {count} complaint item(s) to {technician.full_name or technician.username}.")
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
    return redirect("tickets:detail", pk=ticket.pk)


@require_POST
@role_required(Role.TECHNICIAN)
def accept_item_view(request, item_id: int):
    """Technician accepts assigned complaint item."""
    item = get_object_or_404(ComplaintItem, pk=item_id)
    try:
        accept_assignment(item=item, technician=request.user, request=request)
        messages.success(request, f"Accepted item #{item.item_number}.")
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
    return redirect("tickets:detail", pk=item.ticket_id)


@require_POST
@role_required(Role.TECHNICIAN)
def reject_item_view(request, item_id: int):
    """Technician rejects assigned complaint item with mandatory reason."""
    item = get_object_or_404(ComplaintItem, pk=item_id)
    reason = request.POST.get("reason", "").strip()
    try:
        reject_assignment(item=item, technician=request.user, reason=reason, request=request)
        messages.success(request, f"Rejected item #{item.item_number}.")
        return redirect("assignments:my_assignments")
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
        return redirect("tickets:detail", pk=item.ticket_id)


@require_POST
@role_required(Role.TECHNICIAN, Role.SUPER_ADMIN, Role.ADMIN)
def transition_item_view(request, item_id: int):
    """Transition item to In Progress, On Hold, or Resolved."""
    item = get_object_or_404(ComplaintItem, pk=item_id)
    target_status = request.POST.get("target_status", "").strip()
    reason = request.POST.get("reason", "").strip()
    work_notes = request.POST.get("work_notes", "").strip()
    resolution_details = request.POST.get("resolution_details", "").strip()
    try:
        update_complaint_status(
            item=item,
            target_status=target_status,
            actor=request.user,
            reason=reason,
            work_notes=work_notes,
            resolution_details=resolution_details,
            request=request,
        )
        messages.success(request, f"Item #{item.item_number} updated to {item.get_status_display()}.")
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
    return redirect("tickets:detail", pk=item.ticket_id)
