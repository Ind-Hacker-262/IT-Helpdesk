import os

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import Role, SystemSetting, User
from apps.accounts.permissions import role_required
from apps.assets.services import resolve_qr_scan
from apps.departments.models import Department
from .forms import CommentForm, PriorityUpdateForm, PublicTicketForm, parse_complaint_items_from_post
from .models import Attachment, ComplaintItem, Priority, ProblemCategory, Ticket, TicketStatus
from .ratelimit import rate_limit
from .services import (
    add_ticket_comment,
    confirm_ticket_resolution_by_staff,
    create_ticket_with_items,
    reopen_complaint_item_by_staff,
    update_ticket_priority,
)


@rate_limit("qr_submit", limit=30, window_seconds=60)
def public_qr_report(request, asset_id: str | None = None):
    """Public QR scan & complaint submission view (supports active, inactive fallback, and general)."""
    token = request.GET.get("t", "").strip()
    if asset_id:
        resolution = resolve_qr_scan(asset_id, token)
    else:
        allow_general = bool(SystemSetting.get_value("enable_general_helpdesk_fallback", True))
        from apps.assets.services import QRScanResolution

        resolution = QRScanResolution(
            outcome="GENERAL_HELPDESK" if allow_general else "INVALID_QR",
            message="" if allow_general else "General helpdesk submission is currently disabled.",
            allow_general_fallback=allow_general,
        )

    can_submit = resolution.outcome == "ACTIVE_DEVICE" or resolution.allow_general_fallback
    form = PublicTicketForm(request.POST or None)
    submitted_items = parse_complaint_items_from_post(request.POST) if request.method == "POST" else []

    if request.method == "POST" and can_submit and form.is_valid():
        if not submitted_items:
            messages.error(request, "Please describe at least one complaint item.")
        else:
            if resolution.outcome == "ACTIVE_DEVICE":
                target_device = resolution.device
                target_department = resolution.department
                is_fallback = False
            elif resolution.outcome == "INACTIVE_DEVICE":
                target_device = None
                target_department = resolution.department
                is_fallback = True
            else:
                target_device = None
                target_department = form.cleaned_data.get("department")
                is_fallback = True

            if target_department is None:
                form.add_error("department", "Please select a department.")
            else:
                files = request.FILES.getlist("attachments")
                try:
                    ticket = create_ticket_with_items(
                        department=target_department,
                        device=target_device,
                        reporter_name=form.cleaned_data["reporter_name"],
                        reporter_phone=form.cleaned_data.get("reporter_phone", ""),
                        reporter_email=form.cleaned_data.get("reporter_email", ""),
                        priority=form.cleaned_data["priority"],
                        items_data=submitted_items,
                        files=files,
                        is_general_fallback=is_fallback,
                        request=request,
                    )
                    return redirect(f"/track/{ticket.tracking_token}/?created=1")
                except ValidationError as exc:
                    messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))

    open_tickets = []
    if resolution.outcome == "ACTIVE_DEVICE" and resolution.device is not None:
        open_tickets = list(
            Ticket.objects.filter(device=resolution.device)
            .exclude(overall_status=TicketStatus.CLOSED)
            .order_by("-created_at")[:5]
        )
    show_existing_choices = bool(
        open_tickets and request.method == "GET" and request.GET.get("new") != "1"
    )

    return render(
        request,
        "tickets/public_report.html",
        {
            "resolution": resolution,
            "can_submit": can_submit,
            "form": form,
            "problem_categories": ProblemCategory.CHOICES,
            "departments": Department.objects.filter(is_active=True),
            "submitted_items": submitted_items,
            "open_tickets": open_tickets,
            "show_existing_choices": show_existing_choices,
            "qr_token": token,
        },
    )


@rate_limit("track_lookup", limit=60, window_seconds=60)
def public_track_ticket(request, tracking_token: str):
    """Staff ticket tracking page secured by unguessable tracking_token."""
    ticket = get_object_or_404(
        Ticket.objects.select_related("device", "department"),
        tracking_token=tracking_token,
    )
    items = ticket.items.select_related("assigned_technician").all()
    public_comments = ticket.comments.filter(is_internal=False).select_related("complaint_item")
    attachments = ticket.attachments.all()
    history = ticket.status_history.select_related("complaint_item").all()
    just_created = request.GET.get("created") == "1"

    return render(
        request,
        "tickets/public_track.html",
        {
            "ticket": ticket,
            "items": items,
            "public_comments": public_comments,
            "attachments": attachments,
            "history": history,
            "just_created": just_created,
            "has_resolved_items": items.filter(status=TicketStatus.RESOLVED).exists(),
        },
    )


@require_POST
@rate_limit("track_action", limit=30, window_seconds=60)
def public_confirm_resolution(request, tracking_token: str):
    """Staff confirms resolution of resolved complaint items."""
    ticket = get_object_or_404(Ticket, tracking_token=tracking_token)
    try:
        confirm_ticket_resolution_by_staff(ticket=ticket, request=request)
        messages.success(request, "Resolution confirmed. Ticket updated.")
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
    return redirect("public_track", tracking_token=tracking_token)


@require_POST
@rate_limit("track_action", limit=30, window_seconds=60)
def public_reopen_item(request, tracking_token: str, item_id: int):
    """Staff reopens a resolved or closed complaint item."""
    ticket = get_object_or_404(Ticket, tracking_token=tracking_token)
    item = get_object_or_404(ComplaintItem, pk=item_id, ticket=ticket)
    reason = request.POST.get("reason", "").strip()
    try:
        reopen_complaint_item_by_staff(ticket=ticket, item=item, reason=reason, request=request)
        messages.success(request, f"Complaint #{item.item_number} reopened.")
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
    return redirect("public_track", tracking_token=tracking_token)


@require_POST
@rate_limit("track_action", limit=30, window_seconds=60)
def public_add_comment(request, tracking_token: str):
    """Staff adds a public follow-up message on their ticket."""
    ticket = get_object_or_404(Ticket, tracking_token=tracking_token)
    body = request.POST.get("body", "").strip()
    try:
        add_ticket_comment(ticket=ticket, body=body, author=None, author_name=ticket.reporter_name, is_internal=False)
        messages.success(request, "Reply posted.")
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
    return redirect("public_track", tracking_token=tracking_token)


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.TECHNICIAN)
def ticket_list(request):
    """Internal ticket list scoped by role and filters."""
    qs = Ticket.objects.select_related("department", "device").prefetch_related("items").all()
    if request.user.is_technician:
        qs = qs.filter(items__assigned_technician=request.user).distinct()

    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()
    priority = request.GET.get("priority", "").strip()
    dept_id = request.GET.get("department", "").strip()

    if query:
        qs = qs.filter(
            Q(ticket_number__icontains=query)
            | Q(reporter_name__icontains=query)
            | Q(device__asset_id__icontains=query)
            | Q(items__description__icontains=query)
        ).distinct()
    if status:
        qs = qs.filter(overall_status=status)
    if priority:
        qs = qs.filter(priority=priority)
    if dept_id:
        qs = qs.filter(department_id=dept_id)

    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "tickets/ticket_list.html",
        {
            "page_obj": page_obj,
            "status_choices": TicketStatus.CHOICES,
            "priority_choices": Priority.CHOICES,
            "departments": Department.objects.filter(is_active=True),
            "filters": {"q": query, "status": status, "priority": priority, "department": dept_id},
        },
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.TECHNICIAN)
def ticket_detail(request, pk: int):
    """Detailed internal ticket view with complaint items, notes, history, and actions."""
    ticket = get_object_or_404(
        Ticket.objects.select_related("department", "device"),
        pk=pk,
    )
    if request.user.is_technician and not ticket.items.filter(assigned_technician=request.user).exists():
        raise PermissionDenied("You are not assigned to any complaint item in this ticket.")

    items = ticket.items.select_related("assigned_technician").all()
    if request.user.is_technician:
        visible_items = items
    else:
        visible_items = items

    can_admin_manage = request.user.has_role(Role.SUPER_ADMIN, Role.ADMIN)
    technicians = User.objects.filter(role__code=Role.TECHNICIAN, is_active=True) if can_admin_manage else []
    escalation_targets = (
        User.objects.filter(role__code__in=[Role.SUPER_ADMIN, Role.ADMIN], is_active=True)
        if can_admin_manage
        else []
    )
    priority_form = PriorityUpdateForm(initial={"priority": ticket.priority})
    comment_form = CommentForm()

    return render(
        request,
        "tickets/ticket_detail.html",
        {
            "ticket": ticket,
            "items": visible_items,
            "comments": ticket.comments.select_related("author", "complaint_item").all(),
            "attachments": ticket.attachments.all(),
            "history": ticket.status_history.select_related("complaint_item", "changed_by").all(),
            "can_admin_manage": can_admin_manage,
            "technicians": technicians,
            "escalation_targets": escalation_targets,
            "priority_form": priority_form,
            "comment_form": comment_form,
        },
    )


@require_POST
@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def ticket_update_priority(request, pk: int):
    """Admin/Super Admin updates ticket priority."""
    ticket = get_object_or_404(Ticket, pk=pk)
    form = PriorityUpdateForm(request.POST)
    if form.is_valid():
        update_ticket_priority(
            ticket=ticket,
            new_priority=form.cleaned_data["priority"],
            actor=request.user,
            reason=form.cleaned_data.get("reason", ""),
            request=request,
        )
        messages.success(request, f"Priority updated to {ticket.get_priority_display()}.")
    return redirect("tickets:detail", pk=ticket.pk)


@require_POST
@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.TECHNICIAN)
def ticket_add_comment(request, pk: int):
    """Authenticated user adds public reply or internal work note."""
    ticket = get_object_or_404(Ticket, pk=pk)
    if request.user.is_technician and not ticket.items.filter(assigned_technician=request.user).exists():
        raise PermissionDenied("Not assigned to this ticket.")
    form = CommentForm(request.POST)
    if form.is_valid():
        item_id = request.POST.get("complaint_item_id")
        item = ComplaintItem.objects.filter(pk=item_id, ticket=ticket).first() if item_id else None
        add_ticket_comment(
            ticket=ticket,
            body=form.cleaned_data["body"],
            author=request.user,
            is_internal=form.cleaned_data.get("is_internal", False),
            complaint_item=item,
        )
        messages.success(request, "Note added.")
    return redirect("tickets:detail", pk=ticket.pk)


def download_attachment(request, pk: int):
    """Protected attachment download requiring either authorized staff auth or matching tracking token."""
    attachment = get_object_or_404(Attachment.objects.select_related("ticket"), pk=pk)
    token = request.GET.get("t", "").strip()

    authorized = False
    if token and token == attachment.ticket.tracking_token:
        authorized = True
    elif request.user.is_authenticated:
        if request.user.has_role(Role.SUPER_ADMIN, Role.ADMIN):
            authorized = True
        elif request.user.is_technician and attachment.ticket.items.filter(assigned_technician=request.user).exists():
            authorized = True

    if not authorized:
        raise PermissionDenied("You do not have access to this attachment.")

    if attachment.file and os.path.exists(attachment.file.path):
        resp = FileResponse(open(attachment.file.path, "rb"), as_attachment=True, filename=attachment.original_filename)
        resp["X-Content-Type-Options"] = "nosniff"
        return resp

    if attachment.file_data is not None:
        resp = HttpResponse(bytes(attachment.file_data), content_type=attachment.content_type or "application/octet-stream")
        resp["Content-Disposition"] = f'attachment; filename="{attachment.original_filename}"'
        resp["X-Content-Type-Options"] = "nosniff"
        return resp

    raise Http404("Attachment file not found.")
