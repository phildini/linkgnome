"""Tests for account views (login, settings)."""
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import MastodonAccount, User


class LoginTest(TestCase):
    def test_login_page_loads(self):
        response = self.client.get(reverse("accounts:login"))
        assert response.status_code == 200

    def test_login_redirects_authenticated(self):
        user = User.objects.create_user(username="t", email="a@b.com", password="x")
        self.client.force_login(user)
        response = self.client.get(reverse("accounts:login"))
        assert response.status_code == 302


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class StagedoorLoginTest(TestCase):
    def test_wrapper_sends_magic_link(self):
        response = self.client.post(
            reverse("accounts:send_link"),
            {"contact": "newuser@example.com"},
        )
        assert response.status_code == 302
        from django.core import mail
        assert len(mail.outbox) == 1
        assert "login" in mail.outbox[0].subject.lower()

    def test_wrapper_invalid_email(self):
        response = self.client.post(
            reverse("accounts:send_link"),
            {"contact": "not-an-email"},
        )
        assert response.status_code == 302

    def test_wrapper_get_returns_405(self):
        response = self.client.get(reverse("accounts:send_link"))
        assert response.status_code == 405


    def test_token_login_creates_user_and_logs_in(self):
        from stagedoor.models import Email, AuthToken

        email_obj, _ = Email.objects.get_or_create(email="new@example.com")
        token = AuthToken.objects.create(token="testtoken123", email=email_obj)
        response = self.client.get(
            reverse("stagedoor:token-login", args=[token.token])
        )
        assert response.status_code == 302
        assert User.objects.filter(email="new@example.com").exists()
        user = User.objects.get(email="new@example.com")
        assert user.is_authenticated
        from django.core import mail
        assert len(mail.outbox) == 1
        welcome_email = mail.outbox[0]
        assert welcome_email.subject == "Welcome to LinkGnome beta"
        assert welcome_email.to == ["new@example.com"]
        assert "Hey " in welcome_email.body
        assert "I'm Philip" in welcome_email.body

    def test_token_login_invalid_token(self):
        response = self.client.get(
            reverse("stagedoor:token-login", args=["invalidtoken"])
        )
        assert response.status_code == 302


class SettingsTest(TestCase):
    def test_settings_requires_login(self):
        response = self.client.get(reverse("accounts:settings"))
        assert response.status_code == 302

    def test_settings_shows_account_info(self):
        user = User.objects.create_user(
            username="set_user", email="s@b.com", password="x"
        )
        self.client.force_login(user)
        response = self.client.get(reverse("accounts:settings"))
        assert response.status_code == 200
        assert b"set_user" in response.content

    def test_settings_shows_disconnected_status(self):
        user = User.objects.create_user(
            username="alone", email="a@b.com", password="x",
        )
        self.client.force_login(user)
        response = self.client.get(reverse("accounts:settings"))
        assert b"Not connected" in response.content

    def test_settings_prompts_reconnect_for_blank_mastodon_identity(self):
        user = User.objects.create_user(
            username="blank_masto", email="b@b.com", password="x",
        )
        self.client.force_login(user)
        account = MastodonAccount.objects.create(
            user=user,
            instance_url="https://mastodon.social",
            access_token="token",
            mastodon_user_id="",
            mastodon_username="",
        )
        response = self.client.get(reverse("accounts:settings"))
        assert b"Reconnect required" in response.content
        reconnect_url = reverse(
            "accounts:reconnect_mastodon", args=[account.id]
        ).encode()
        assert reconnect_url in response.content

    def test_settings_does_not_prompt_reconnect_for_complete_identity(self):
        user = User.objects.create_user(
            username="complete_masto", email="c@b.com", password="x",
        )
        self.client.force_login(user)
        MastodonAccount.objects.create(
            user=user,
            instance_url="https://mastodon.social",
            access_token="token",
            mastodon_user_id="42",
            mastodon_username="alice",
        )
        response = self.client.get(reverse("accounts:settings"))
        assert b"Reconnect required" not in response.content
        assert b"alice" in response.content
