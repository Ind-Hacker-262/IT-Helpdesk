from typing import Any

from .models import AuditLog


def get_client_ip(request) -> str | None:
    """Return the remote IP address from the WSGI request."""
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def log_audit(
    *,
    action: str,
    target_model: str,
    summary: str,
    target_id: Any = "",
    actor=None,
    actor_identifier: str = "",
    changes: dict | None = None,
    request=None,
) -> AuditLog:
    """Record an immutable audit log entry."""
    if actor is not None and not getattr(actor, "is_authenticated", True):
        actor = None
    if not actor_identifier:
        if actor is not None:
            actor_identifier = actor.username
        elif request is not None:
            actor_identifier = get_client_ip(request) or "anonymous"
        else:
            actor_identifier = "system"

    user_agent = ""
    if request is not None:
        user_agent = (request.META.get("HTTP_USER_AGENT") or "")[:255]

    return AuditLog.objects.create(
        actor=actor,
        actor_identifier=actor_identifier[:150],
        action=action,
        target_model=target_model,
        target_id=str(target_id)[:64],
        summary=summary[:255],
        changes=changes or {},
        ip_address=get_client_ip(request),
        user_agent=user_agent,
    )
