from functools import wraps

from django.core.cache import cache
from django.http import HttpResponse

from apps.audit.services import get_client_ip


def rate_limit(key_prefix: str, limit: int = 30, window_seconds: int = 60):
    """Simple sliding-bucket rate limit backed by Django cache (Redis in prod)."""

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            ip = get_client_ip(request) or "unknown"
            cache_key = f"rl:{key_prefix}:{ip}"
            current = cache.get(cache_key, 0)
            if current >= limit:
                return HttpResponse("Too many requests. Please wait and try again.", status=429)
            if current == 0:
                cache.set(cache_key, 1, timeout=window_seconds)
            else:
                try:
                    cache.incr(cache_key)
                except ValueError:
                    cache.set(cache_key, 1, timeout=window_seconds)
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
