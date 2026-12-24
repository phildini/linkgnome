"""Retry backfilling Mastodon account identities for existing accounts."""
import httpx
from django.core.management.base import BaseCommand
from django.db import IntegrityError
from django.db.models import Q

from accounts.mastodon import fetch_identity_fields
from accounts.models import MastodonAccount


class Command(BaseCommand):
    help = "Retry filling blank Mastodon account IDs and usernames."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would change without updating accounts.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        accounts = MastodonAccount.objects.filter(
            Q(mastodon_user_id="") | Q(mastodon_username="")
        ).order_by("pk")

        scanned = filled = needs_reconnect = failed = 0
        for account in accounts.iterator():
            if account.has_identity:
                continue
            scanned += 1
            try:
                identity = fetch_identity_fields(
                    account.instance_url,
                    account.access_token,
                    timeout=10.0,
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (401, 403):
                    needs_reconnect += 1
                else:
                    failed += 1
                continue
            except Exception:
                failed += 1
                continue

            if not identity["mastodon_user_id"] or not identity["mastodon_username"]:
                failed += 1
                continue

            if dry_run:
                filled += 1
                continue

            update_fields = []
            if not account.mastodon_user_id:
                account.mastodon_user_id = identity["mastodon_user_id"]
                update_fields.append("mastodon_user_id")
            if not account.mastodon_username:
                account.mastodon_username = identity["mastodon_username"]
                update_fields.append("mastodon_username")
            try:
                account.save(update_fields=update_fields)
            except IntegrityError:
                failed += 1
                continue
            filled += 1

        verb = "would fill" if dry_run else "filled"
        self.stdout.write(
            f"Scanned {scanned} incomplete Mastodon account(s): "
            f"{verb}={filled}, needs_reconnect={needs_reconnect}, failed={failed}"
        )
