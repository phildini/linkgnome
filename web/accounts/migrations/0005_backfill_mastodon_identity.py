"""Backfill Mastodon account IDs and usernames for existing accounts."""
import logging

from django.db import IntegrityError, migrations
from django.db.models import Q

logger = logging.getLogger(__name__)


def backfill_mastodon_identities(apps, schema_editor):
    MastodonAccount = apps.get_model("accounts", "MastodonAccount")
    from accounts.mastodon import fetch_identity_fields

    accounts = MastodonAccount.objects.filter(
        Q(mastodon_user_id="") | Q(mastodon_username="")
    ).iterator()

    for account in accounts:
        if account.mastodon_user_id and account.mastodon_username:
            continue
        try:
            identity = fetch_identity_fields(
                account.instance_url,
                account.access_token,
                timeout=10.0,
            )
        except Exception as exc:
            logger.warning(
                "Could not backfill Mastodon identity for account %s: %s",
                account.pk,
                exc,
            )
            continue

        update_fields = []
        if not account.mastodon_user_id and identity["mastodon_user_id"]:
            account.mastodon_user_id = identity["mastodon_user_id"]
            update_fields.append("mastodon_user_id")
        if not account.mastodon_username and identity["mastodon_username"]:
            account.mastodon_username = identity["mastodon_username"]
            update_fields.append("mastodon_username")
        if not update_fields:
            continue
        try:
            account.save(update_fields=update_fields)
        except IntegrityError:
            logger.warning(
                "Skipping Mastodon identity backfill for account %s due to duplicate",
                account.pk,
            )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_user_cancel_at_period_end_user_current_period_end_and_more"),
    ]

    operations = [
        migrations.RunPython(backfill_mastodon_identities, migrations.RunPython.noop),
    ]
