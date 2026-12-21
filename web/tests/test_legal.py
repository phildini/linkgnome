"""Tests for legal pages and the health check."""

from django.test import TestCase
from django.urls import reverse


class LegalPagesTest(TestCase):
    def test_legal_pages_load(self):
        for name in ("terms", "privacy", "refunds"):
            response = self.client.get(reverse(f"feeds:{name}"))
            assert response.status_code == 200
            assert b"Last updated" in response.content


class HealthCheckTest(TestCase):
    def test_health_check_reports_database(self):
        response = self.client.get("/health/")
        assert response.status_code == 200
        assert response.content == b"ok"
