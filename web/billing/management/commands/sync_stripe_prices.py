"""Create Stripe Products/Prices for local billing.Price rows.

Idempotent: existing `stripe_price_id` values are left alone, and Stripe prices
are tagged with the local Price id so re-runs can reuse them.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from billing.models import Price
from billing.stripe_utils import obj_metadata


class Command(BaseCommand):
    help = "Create Stripe Products/Prices for active local Price rows."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print what would be created without calling Stripe.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        if not settings.STRIPE_SECRET_KEY and not dry_run:
            raise CommandError("STRIPE_SECRET_KEY is not set.")

        prices = list(Price.objects.filter(active=True).order_by("amount_dollars"))

        if dry_run:
            for price in prices:
                if price.stripe_price_id:
                    self.stdout.write(f"Would skip {price}: already configured")
                else:
                    self.stdout.write(
                        f"Would create Stripe price {price.amount_dollars} "
                        f"USD/{price.interval}"
                    )
            return

        import stripe

        stripe.api_key = settings.STRIPE_SECRET_KEY

        product = self._get_or_create_product(stripe)
        if product is None:
            raise CommandError("Could not create a Stripe product.")

        for price in prices:
            if price.stripe_price_id:
                self.stdout.write(f"Skipping {price}: already has {price.stripe_price_id}")
                continue

            existing = self._find_existing_price(stripe, price)
            if existing:
                price.stripe_price_id = existing.id
                price.save(update_fields=["stripe_price_id"])
                self.stdout.write(f"Linked {price} to existing {existing.id}")
                continue

            created = stripe.Price.create(
                unit_amount=price.amount_dollars * 100,
                currency="usd",
                recurring={"interval": price.interval},
                product=product.id,
                metadata={"linkgnome_price_id": str(price.id)},
            )
            price.stripe_price_id = created.id
            price.save(update_fields=["stripe_price_id"])
            self.stdout.write(
                self.style.SUCCESS(f"Created {created.id} for {price}")
            )

    def _get_or_create_product(self, stripe):
        for product in stripe.Product.list(active=True, limit=100).auto_paging_iter():
            if obj_metadata(product).get("linkgnome_plan") == "gnome":
                return product

        return stripe.Product.create(
            name="LinkGnome Gnome",
            description="Unlimited linked accounts and extended feed history.",
            metadata={"linkgnome_plan": "gnome"},
        )

    def _find_existing_price(self, stripe, price):
        prices = stripe.Price.list(active=True, limit=100).auto_paging_iter()
        for candidate in prices:
            if obj_metadata(candidate).get("linkgnome_price_id") == str(price.id):
                return candidate
        return None
