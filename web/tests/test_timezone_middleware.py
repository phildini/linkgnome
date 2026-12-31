"""Tests for viewer-timezone localization (cookie + middleware)."""

from datetime import datetime
from datetime import timezone as dt_timezone
from zoneinfo import ZoneInfo

from accounts.models import User
from config.middleware import TimezoneMiddleware
from django.conf import settings
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone


class TimezoneMiddlewareTest(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.addCleanup(timezone.deactivate)

    def _current_tz_for(self, cookies):
        seen = {}

        def view(request):
            seen["tz"] = timezone.get_current_timezone()
            return HttpResponse("ok")

        middleware = TimezoneMiddleware(view)
        request = self.factory.get("/")
        request.COOKIES.update(cookies)
        middleware(request)
        return seen["tz"]

    def test_activates_timezone_from_cookie(self):
        assert self._current_tz_for({"tz": "America/Los_Angeles"}) == ZoneInfo(
            "America/Los_Angeles"
        )

    def test_activates_percent_encoded_cookie(self):
        assert self._current_tz_for({"tz": "America%2FLos_Angeles"}) == ZoneInfo(
            "America/Los_Angeles"
        )

    def test_falls_back_when_cookie_missing(self):
        assert self._current_tz_for({}) == ZoneInfo(settings.TIME_ZONE)

    def test_falls_back_when_cookie_invalid(self):
        assert self._current_tz_for({"tz": "Not/AZone"}) == ZoneInfo(settings.TIME_ZONE)

    def test_falls_back_when_cookie_not_a_timezone(self):
        assert self._current_tz_for({"tz": "../../etc/passwd"}) == ZoneInfo(
            settings.TIME_ZONE
        )

    def test_timezone_does_not_leak_to_next_request(self):
        self._current_tz_for({"tz": "America/Los_Angeles"})
        assert self._current_tz_for({}) == ZoneInfo(settings.TIME_ZONE)


class LocalizedRenderTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tz_user", email="tz@example.com", password="x"
        )
        self.user.last_refresh_at = datetime(
            2026, 12, 30, 7, 0, tzinfo=dt_timezone.utc
        )
        self.user.save(update_fields=["last_refresh_at"])
        self.client.force_login(self.user)

    def test_refresh_button_renders_in_cookie_timezone(self):
        self.client.cookies["tz"] = "America/Los_Angeles"
        response = self.client.get(reverse("feeds:refresh_button"))
        assert response.status_code == 200
        assert b"Dec 29, 11:00 PM" in response.content

    def test_refresh_button_renders_encoded_cookie_timezone(self):
        self.client.cookies["tz"] = "America%2FLos_Angeles"
        response = self.client.get(reverse("feeds:refresh_button"))
        assert response.status_code == 200
        assert b"Dec 29, 11:00 PM" in response.content

    def test_refresh_button_uses_default_without_cookie(self):
        response = self.client.get(reverse("feeds:refresh_button"))
        assert response.status_code == 200
        assert b"Dec 30, 1:00 AM" in response.content

    def test_base_template_sets_timezone_cookie(self):
        response = self.client.get(reverse("feeds:terms"))
        assert response.status_code == 200
        assert b"resolvedOptions().timeZone" in response.content
        assert b"document.cookie = 'tz=' + tz" in response.content
        assert b"encodeURIComponent" not in response.content
