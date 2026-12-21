"""Tests for plan entitlements and server-side gating."""

from accounts.entitlements import get_limits
from accounts.models import User
from django.test import TestCase
from django.urls import reverse
from feeds.views import _effective_time_range


class EntitlementLimitsTest(TestCase):
    def test_free_limits(self):
        limits = get_limits("free")
        assert limits.max_mastodon_accounts == 1
        assert limits.max_bluesky_accounts == 1
        assert limits.time_ranges == ("24h",)

    def test_gnome_limits(self):
        limits = get_limits("gnome")
        assert limits.max_mastodon_accounts > 1
        assert limits.max_bluesky_accounts > 1
        assert "7d" in limits.time_ranges
        assert "30d" in limits.time_ranges
        assert "all" in limits.time_ranges

    def test_unknown_plan_falls_back_to_free(self):
        assert get_limits("wizard") == get_limits("free")
        assert get_limits(None) == get_limits("free")


class TimeRangeGatingTest(TestCase):
    def setUp(self):
        self.free = User.objects.create_user(
            username="free_user", email="free@example.com", password="x",
        )
        self.gnome = User.objects.create_user(
            username="gnome_user", email="gnome@example.com", password="x",
            plan="gnome",
        )

    def test_free_user_is_limited_to_24h(self):
        for requested in ("7d", "30d", "all", "invalid"):
            assert _effective_time_range(self.free, requested) == "24h"
        assert _effective_time_range(self.free, "24h") == "24h"

    def test_gnome_user_can_use_extended_ranges(self):
        for requested in ("24h", "7d", "30d", "all"):
            assert _effective_time_range(self.gnome, requested) == requested
        assert _effective_time_range(self.gnome, "invalid") == "24h"

    def test_free_dashboard_request_for_7d_stays_on_24h(self):
        self.client.force_login(self.free)
        response = self.client.get(reverse("feeds:dashboard") + "?range=7d")
        assert response.status_code == 200
        assert response.context["current_range"] == "24h"
        assert "7d" not in response.context["allowed_ranges"]
