"""Project middleware."""

from urllib.parse import unquote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

TIMEZONE_COOKIE_NAME = "tz"


class TimezoneMiddleware:
    """Activate the viewer's timezone from the ``tz`` cookie.

    The cookie is set client-side (see ``templates/base.html``) from
    ``Intl.DateTimeFormat().resolvedOptions().timeZone``. Django's ``date`` and
    ``time`` template filters are registered with ``expects_localtime=True``, so
    activating the zone here makes server-rendered datetimes — including HTMX
    partials — display in the viewer's timezone. Missing or invalid cookies fall
    back to the default ``TIME_ZONE``.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tzname = request.COOKIES.get(TIMEZONE_COOKIE_NAME)
        if tzname:
            try:
                timezone.activate(ZoneInfo(unquote(tzname)))
            except (ValueError, ZoneInfoNotFoundError):
                timezone.deactivate()
        else:
            timezone.deactivate()
        return self.get_response(request)
