"""Tests for staff OIDC login."""
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

from accounts.models import User
from accounts.oidc import grant_admin
from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from social_core.backends.open_id_connect import OpenIdConnectAuth
from social_core.pipeline.social_auth import associate_by_email
from social_django.utils import load_backend, load_strategy

OIDC_CONFIG = {
    "issuer": "https://auth.galaxybrain.co",
    "authorization_endpoint": "https://auth.galaxybrain.co/authorize",
    "token_endpoint": "https://auth.galaxybrain.co/token",
    "userinfo_endpoint": "https://auth.galaxybrain.co/userinfo",
    "jwks_uri": "https://auth.galaxybrain.co/jwks",
    "token_endpoint_auth_methods_supported": ["client_secret_basic"],
}


@override_settings(
    SOCIAL_AUTH_OIDC_KEY="test-client-id",
    SOCIAL_AUTH_OIDC_SECRET="test-client-secret",
    SOCIAL_AUTH_OIDC_AUTHORIZATION_URL="",
)
class OIDCLoginURLTest(TestCase):
    def test_login_oidc_redirects_to_authorize_url(self):
        with patch.object(OpenIdConnectAuth, "oidc_config", return_value=OIDC_CONFIG):
            response = self.client.get("/login/oidc")

        assert response.status_code == 302
        parsed = urlparse(response["Location"])
        assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == (
            "https://auth.galaxybrain.co/authorize"
        )
        query = parse_qs(parsed.query)
        assert query["client_id"] == ["test-client-id"]
        assert query["response_type"] == ["code"]
        assert "groups" in query["scope"][0].split()
        assert query["code_challenge_method"] == ["S256"]
        assert query["code_challenge"]
        assert query["redirect_uri"][0].endswith("/complete/oidc")
        assert query["state"]
        assert query["nonce"]

    def test_login_oidc_with_trailing_slash_redirects_to_authorize_url(self):
        with patch.object(OpenIdConnectAuth, "oidc_config", return_value=OIDC_CONFIG):
            response = self.client.get("/login/oidc/")

        assert response.status_code == 302
        parsed = urlparse(response["Location"])
        assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == (
            "https://auth.galaxybrain.co/authorize"
        )

    def test_post_login_oidc_also_redirects_to_authorize_url(self):
        with patch.object(OpenIdConnectAuth, "oidc_config", return_value=OIDC_CONFIG):
            response = self.client.post("/login/oidc")

        assert response.status_code == 302
        parsed = urlparse(response["Location"])
        assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == (
            "https://auth.galaxybrain.co/authorize"
        )

    def test_social_urls_have_no_trailing_slash(self):
        assert reverse("social:begin", args=["oidc"]) == "/login/oidc"
        assert reverse("social:complete", args=["oidc"]) == "/complete/oidc"


@override_settings(
    SOCIAL_AUTH_OIDC_KEY="test-client-id",
    SOCIAL_AUTH_OIDC_SECRET="test-client-secret",
)
class AdminLoginRedirectTest(TestCase):
    def test_admin_login_redirects_to_oidc_login(self):
        response = self.client.get("/admin/login/?next=/admin/foo/")

        assert response.status_code == 302
        parsed = urlparse(response["Location"])
        assert parsed.path == "/login/oidc"
        assert parse_qs(parsed.query)["next"] == ["/admin/foo/"]

    @override_settings(SOCIAL_AUTH_OIDC_KEY="", SOCIAL_AUTH_OIDC_SECRET="")
    def test_admin_login_renders_when_unconfigured(self):
        response = self.client.get("/admin/login/")

        assert response.status_code == 200
        assert b"Log in" in response.content or b"login" in response.content.lower()


class PipelineSettingsTest(TestCase):
    def test_pipeline_includes_email_association_and_grant_admin(self):
        pipeline = list(settings.SOCIAL_AUTH_PIPELINE)
        assert "social_core.pipeline.social_auth.associate_by_email" in pipeline
        assert "accounts.oidc.grant_admin" in pipeline
        assert pipeline.index("accounts.oidc.grant_admin") > pipeline.index(
            "social_core.pipeline.user.create_user"
        )


@override_settings(OIDC_ADMIN_GROUPS=["admins"])
class GrantAdminTest(TestCase):
    def _backend(self, groups):
        backend = Mock()
        backend.get_user_groups.return_value = groups
        return backend

    def test_existing_admin_group_user_is_upgraded(self):
        user = User.objects.create_user(username="existing", email="e@example.com", password="x")
        assert not user.is_staff
        assert not user.is_superuser

        grant_admin(backend=self._backend(["admins"]), response={}, user=user)

        user.refresh_from_db()
        assert user.is_staff
        assert user.is_superuser

    def test_non_admin_user_is_unchanged(self):
        user = User.objects.create_user(username="regular", email="r@example.com", password="x")

        grant_admin(backend=self._backend(["members"]), response={"groups": ["members"]}, user=user)

        user.refresh_from_db()
        assert not user.is_staff
        assert not user.is_superuser

    def test_fresh_user_in_admin_group_is_promoted(self):
        user = User.objects.create_user(username="fresh", email="f@example.com", password="x")

        grant_admin(
            backend=self._backend(["admins"]),
            response={"groups": ["admins"]},
            user=user,
        )

        user.refresh_from_db()
        assert user.is_staff
        assert user.is_superuser

    @override_settings(OIDC_ADMIN_GROUPS=["staffers", "operators"])
    def test_custom_admin_groups_are_honored(self):
        user = User.objects.create_user(username="custom", email="c@example.com", password="x")

        grant_admin(backend=self._backend(["operators"]), response={}, user=user)

        user.refresh_from_db()
        assert user.is_staff
        assert user.is_superuser

    def test_missing_user_returns_none(self):
        assert grant_admin(backend=self._backend(["admins"]), response={}, user=None) is None


@override_settings(
    SOCIAL_AUTH_OIDC_KEY="test-client-id",
    SOCIAL_AUTH_OIDC_SECRET="test-client-secret",
)
class EmailAssociationTest(TestCase):
    def test_oidc_email_matches_existing_user(self):
        existing = User.objects.create_user(
            username="existing", email="match@example.com", password="x"
        )
        request = RequestFactory().get("/complete/oidc")
        request.session = SessionStore()
        strategy = load_strategy(request)
        backend = load_backend(
            strategy, "oidc", reverse("social:complete", args=["oidc"])
        )

        result = associate_by_email(backend, {"email": "match@example.com"})

        assert result == {"user": existing, "is_new": False}
