from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Notification
from .services import mark_notification_read


@login_required
def notification_list(request):
    """Display notifications for the logged-in user."""
    qs = Notification.objects.filter(recipient=request.user).select_related("ticket")
    if request.GET.get("unread") == "1":
        qs = qs.filter(is_read=False)
    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "notifications/notification_list.html",
        {"page_obj": page_obj, "unread_only": request.GET.get("unread") == "1"},
    )


@require_POST
@login_required
def mark_read(request, pk: int):
    """Mark a single notification as read."""
    notif = get_object_or_404(Notification, pk=pk, recipient=request.user)
    mark_notification_read(notif)
    next_url = request.POST.get("next") or "notifications:list"
    if next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
    return redirect("notifications:list")


@require_POST
@login_required
def mark_all_read(request):
    """Mark all unread notifications for the user as read."""
    Notification.objects.filter(recipient=request.user, is_read=False).update(
        is_read=True,
        read_at=timezone.now(),
    )
    return redirect("notifications:list")
