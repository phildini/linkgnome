"""Tests for the Mastodon identity backfill management command."""
from io import StringIO
from unittest.mock import patch

import httpx
from django.core.management import call_command
from django.test import TestCase

from accounts.models import MastodonAccount, User


class BackfillMastodonIdentitiesCommandTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="backfill_cmd", email="backfill@example.com", password="x"
        )

    def _run(self, *args):
        stdout = StringIO()
        call_command("backfill_mastodon_identities", *args, stdout=stdout)
        return stdout.getvalue()

    def _create_account(self, **overrides):
        defaults = {
            "user": self.user,
            "instance_url": "https://mastodon.social",
            "access_token": "token_abc",
            "mastodon_user_id": "",
            "mastodon_username": "",
        }
        defaults.update(overrides)
        return MastodonAccount.objects.create(**defaults)

    def test_fills_blank_identity(self):
        account = self._create_account()
        with patch(
            "accounts.management.commands.backfill_mastodon_identities.fetch_identity_fields",
            return_value={
                "mastodon_user_id": "42",
                "mastodon_username": "alice",
            },
        ) as fetch:
            output = self._run()

        fetch.assert_called_once_with(
            "https://mastodon.social", "token_abc", timeout=10.0
        )
        account.refresh_from_db()
        assert account.mastodon_user_id == "42"
        assert account.mastodon_username == "alice"
        assert "filled=1" in output

    def test_preserves_existing_field_and_fills_missing_one(self):
        account = self._create_account(mastodon_user_id="42")
        with patch(
            "accounts.management.commands.backfill_mastodon_identities.fetch_identity_fields",
            return_value={
                "mastodon_user_id": "99",
                "mastodon_username": "alice",
            },
        ):
            self._run()

        account.refresh_from_db()
        assert account.mastodon_user_id == "42"
        assert account.mastodon_username == "alice"

    def test_reports_insufficient_scope_as_needs_reconnect(self):
        account = self._create_account()
        error = httpx.HTTPStatusError(
            "403 Forbidden",
            request=httpx.Request(
                "GET",
                "https://mastodon.social/api/v1/accounts/verify_credentials",
            ),
            response=httpx.Response(403),
        )
        with patch(
            "accounts.management.commands.backfill_mastodon_identities.fetch_identity_fields",
            side_effect=error,
        ):
            output = self._run()

        account.refresh_from_db()
        assert account.mastodon_user_id == ""
        assert "needs_reconnect=1" in output
        assert "filled=0" in output

    def test_dry_run_does_not_update_accounts(self):
        account = self._create_account()
        with patch(
            "accounts.management.commands.backfill_mastodon_identities.fetch_identity_fields",
            return_value={
                "mastodon_user_id": "42",
                "mastodon_username": "alice",
            },
        ):
            output = self._run("--dry-run")

        account.refresh_from_db()
        assert account.mastodon_user_id == ""
        assert "would fill=1" in output

    def test_skips_complete_accounts(self):
        self._create_account(
            mastodon_user_id="42",
            mastodon_username="alice",
        )
        with patch(
            "accounts.management.commands.backfill_mastodon_identities.fetch_identity_fields",
        ) as fetch:
            output = self._run()

        fetch.assert_not_called()
        assert "Scanned 0 incomplete Mastodon account(s)" in output
