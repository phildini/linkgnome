"""Report what is missing before accepting live payments."""

from django.conf import settings
from django.contrib.sites.models import Site
from django.core.management.base import BaseCommand

from billing.models import Price

DEFAULT_SECRET = "insecure-dev-key-change-in-production"


class Command(BaseCommand):
    help = "Print a pre-launch billing/config checklist. No secrets are shown."

    def handle(self, *args, **options):
        failures = 0

        def check(label, ok, detail=""):
            nonlocal failures
            if ok:
                self.stdout.write(self.style.SUCCESS(f"[ok]   {label}"))
            else:
                failures += 1
                self.stdout.write(self.style.ERROR(f"[fail] {label}"))
                if detail:
                    self.stdout.write(f"       {detail}")

        check("DEBUG is off", not settings.DEBUG, "Set DJANGO_DEBUG=False.")
        check(
            "DJANGO_SECRET_KEY is not the default",
            settings.SECRET_KEY != DEFAULT_SECRET,
            "Set DJANGO_SECRET_KEY via `fly secrets set`.",
        )

        engine = settings.DATABASES.get("default", {}).get("ENGINE", "")
        check(
            "Using Postgres",
            "postgres" in engine,
            "Set DATABASE_URL to a Postgres instance (SQLite is ephemeral on Fly).",
        )
        check(
            "ALLOWED_HOSTS is not a wildcard",
            "*" not in settings.ALLOWED_HOSTS,
            "Set ALLOWED_HOSTS to linkgno.me,www.linkgno.me.",
        )
        check(
            "CSRF trusted origins configured",
            bool(settings.CSRF_TRUSTED_ORIGINS),
            "Set CSRF_TRUSTED_ORIGINS to https://linkgno.me.",
        )
        check(
            "Stripe secret key set",
            bool(settings.STRIPE_SECRET_KEY),
            "Set STRIPE_SECRET_KEY.",
        )
        check(
            "Stripe webhook secret set",
            bool(settings.STRIPE_WEBHOOK_SECRET),
            "Register /stripe/webhook/ with Stripe, then set STRIPE_WEBHOOK_SECRET.",
        )
        check(
            "Stripe price IDs populated",
            not Price.objects.filter(active=True, stripe_price_id="").exists(),
            "Run `manage.py sync_stripe_prices`.",
        )
        check(
            "Email delivery configured",
            "console" not in settings.EMAIL_BACKEND,
            "Set POSTMARK_TOKEN and DEFAULT_FROM_EMAIL.",
        )

        domain = Site.objects.filter(pk=settings.SITE_ID).values_list("domain", flat=True).first()
        check(
            "Site domain is linkgno.me",
            domain == "linkgno.me",
            f"Current site domain: {domain or 'unset'}.",
        )

        if failures:
            self.stdout.write("")
            self.stdout.write(self.style.WARNING(f"{failures} check(s) still need attention."))
        else:
            self.stdout.write("")
            self.stdout.write(self.style.SUCCESS("All launch checks passed."))
