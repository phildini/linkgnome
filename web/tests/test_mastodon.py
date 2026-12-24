"""Tests for Mastodon OAuth helpers."""
from importlib import import_module
from unittest.mock import patch

import respx
from django.apps import apps
from django.test import TestCase
from django.urls import reverse

from accounts.mastodon import (
    register_instance_app,
    build_authorize_url,
    exchange_code,
    fetch_identity,
    clear_instance_cache,
)
from accounts.models import InstanceApp, MastodonAccount, User


class RegisterInstanceAppTest(TestCase):
    @respx.mock
    def test_register_new_instance(self):
        url = "https://mastodon.social"
        respx.post(f"{url}/api/v1/apps").respond(
            200, json={
                "client_id": "client123", "client_secret": "secret456",
            }
        )
        result = register_instance_app(url, "https://example.com/callback")
        assert result["client_id"] == "client123"
        assert result["client_secret"] == "secret456"
        assert InstanceApp.objects.filter(instance_url=url).exists()

    @respx.mock
    def test_register_uses_cache(self):
        url = "https://hachyderm.io"
        InstanceApp.objects.create(
            instance_url=url, client_id="cached_id", client_secret="cached_secret",
        )
        result = register_instance_app(url, "https://example.com/callback")
        assert result["client_id"] == "cached_id"
        assert result["client_secret"] == "cached_secret"

    @respx.mock
    def test_register_fails_on_api_error(self):
        url = "https://mastodon.social"
        respx.post(f"{url}/api/v1/apps").respond(500)
        with self.assertRaises(Exception):
            register_instance_app(url, "https://example.com/callback")

    def test_clear_cache(self):
        InstanceApp.objects.create(
            instance_url="https://a.com", client_id="a", client_secret="b",
        )
        clear_instance_cache("https://a.com")
        assert not InstanceApp.objects.filter(instance_url="https://a.com").exists()


class BuildAuthorizeUrlTest(TestCase):
    def test_builds_url(self):
        url = build_authorize_url(
            "https://mastodon.social", "client123", "https://example.com/cb"
        )
        assert "mastodon.social/oauth/authorize" in url
        assert "client_id=client123" in url
        assert "redirect_uri=https%3A%2F%2Fexample.com%2Fcb" in url
        assert "response_type=code" in url
        assert "scope=read%3Aaccounts+read%3Astatuses+read%3Anotifications" in url


@respx.mock
class ExchangeCodeTest(TestCase):
    def test_exchanges_code(self):
        url = "https://mastodon.social"
        respx.post(f"{url}/oauth/token").respond(
            200, json={
                "access_token": "token_abc",
                "token_type": "Bearer",
                "scope": "read:statuses",
                "created_at": 1234567890,
            }
        )
        result = exchange_code(url, "cid", "csec", "authcode", "https://ex.com/cb")
        assert result["access_token"] == "token_abc"

    def test_exchange_fails(self):
        url = "https://mastodon.social"
        respx.post(f"{url}/oauth/token").respond(400)
        with self.assertRaises(Exception):
            exchange_code(url, "cid", "csec", "badcode", "https://ex.com/cb")


@respx.mock
class FetchIdentityTest(TestCase):
    def test_fetch_identity(self):
        url = "https://mastodon.social"
        respx.get(f"{url}/api/v1/accounts/verify_credentials").respond(
            200, json={"id": "42", "username": "testuser", "display_name": "Test"}
        )
        result = fetch_identity(url, "token_abc")
        assert result["id"] == "42"
        assert result["username"] == "testuser"

    def test_fetch_identity_fails(self):
        url = "https://mastodon.social"
        respx.get(f"{url}/api/v1/accounts/verify_credentials").respond(403)
        with self.assertRaises(Exception):
            fetch_identity(url, "bad_token")


class MastodonCallbackTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="masto_user", email="m@example.com", password="x"
        )
        self.client.force_login(self.user)
        session = self.client.session
        session["mastodon_state"] = {
            "instance_url": "https://mastodon.social",
            "client_id": "cid",
            "client_secret": "csec",
        }
        session.save()

    def test_callback_fetches_identity_when_token_response_lacks_it(self):
        with (
            patch(
                "accounts.views.exchange_code",
                return_value={"access_token": "token_abc", "token_type": "Bearer"},
            ),
            patch(
                "accounts.views.fetch_identity_fields",
                return_value={
                    "mastodon_user_id": "42",
                    "mastodon_username": "alice",
                },
            ) as fetch,
        ):
            response = self.client.get(
                reverse("accounts:mastodon_callback"), {"code": "authcode"}
            )

        assert response.status_code == 302
        fetch.assert_called_once_with("https://mastodon.social", "token_abc")
        account = MastodonAccount.objects.get(user=self.user)
        assert account.mastodon_user_id == "42"
        assert account.mastodon_username == "alice"
        assert account.access_token == "token_abc"

    def test_callback_fails_when_identity_fetch_fails(self):
        with (
            patch(
                "accounts.views.exchange_code",
                return_value={"access_token": "token_abc", "token_type": "Bearer"},
            ),
            patch(
                "accounts.views.fetch_identity_fields",
                side_effect=Exception("verify failed"),
            ),
        ):
            response = self.client.get(
                reverse("accounts:mastodon_callback"), {"code": "authcode"}
            )

        assert response.status_code == 200
        assert not MastodonAccount.objects.filter(user=self.user).exists()


class BackfillMastodonIdentityMigrationTest(TestCase):
    def test_backfills_blank_identity_fields(self):
        migration = import_module(
            "accounts.migrations.0005_backfill_mastodon_identity"
        )
        user = User.objects.create_user(
            username="backfill", email="b@example.com", password="x"
        )
        account = MastodonAccount.objects.create(
            user=user,
            instance_url="https://mastodon.social",
            access_token="token_abc",
            mastodon_user_id="",
            mastodon_username="",
        )
        with patch(
            "accounts.mastodon.fetch_identity_fields",
            return_value={
                "mastodon_user_id": "42",
                "mastodon_username": "alice",
            },
        ) as fetch:
            migration.backfill_mastodon_identities(apps, None)

        fetch.assert_called_once_with(
            "https://mastodon.social", "token_abc", timeout=10.0
        )
        account.refresh_from_db()
        assert account.mastodon_user_id == "42"
        assert account.mastodon_username == "alice"

    def test_migration_skips_accounts_that_fail_identity_lookup(self):
        migration = import_module(
            "accounts.migrations.0005_backfill_mastodon_identity"
        )
        user = User.objects.create_user(
            username="backfill_fail", email="bf@example.com", password="x"
        )
        account = MastodonAccount.objects.create(
            user=user,
            instance_url="https://mastodon.social",
            access_token="token_abc",
            mastodon_user_id="",
            mastodon_username="",
        )
        with patch(
            "accounts.mastodon.fetch_identity_fields",
            side_effect=Exception("403 outside authorized scopes"),
        ):
            migration.backfill_mastodon_identities(apps, None)

        account.refresh_from_db()
        assert account.mastodon_user_id == ""
        assert account.mastodon_username == ""
