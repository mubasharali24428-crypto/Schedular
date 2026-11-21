"""2.1 — the bell count. One unread count per authenticated page render,
fail-safe to zero: a broken inbox must not break every page."""


def unread_notifications(request):
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return {"unread_notifications": 0}
    try:
        from scheduler.models_notify import Notification

        return {"unread_notifications": Notification.objects.filter(
            user=user, read_at__isnull=True).count()}
    except Exception:  # noqa: BLE001 — a count must never take a page down
        return {"unread_notifications": 0}
