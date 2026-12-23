# LinkGnome

A link feed for the Fediverse and ATmosphere. LinkGnome reads your Mastodon and
Bluesky timelines, scores the links your community is sharing, and surfaces the
ones worth reading.

This repo contains two Python packages:

- `linkgnome` (`src/linkgnome/`) — the CLI library: fetchers, scoring, link
  metadata, and a terminal UI.
- `linkgnome-web` (`web/`) — the Django web app: magic-link login, dashboard,
  public trending feed, and Stripe subscriptions.

## Quick start

### CLI library

```bash
uv sync
uv run pytest tests/
uv run linkgnome setup
uv run linkgnome fetch
```

### Web app

```bash
cd web
uv sync
npm install && npm run build
uv run python manage.py migrate
uv run python manage.py createcachetable
uv run python manage.py runserver
```

The web app uses a passwordless email login (django-stagedoor). In development,
emails are printed to the console unless `POSTMARK_TOKEN` is set.

## Environment

| Variable | Purpose |
| --- | --- |
| `DJANGO_SECRET_KEY` | Required in production. Also encrypts stored social tokens. |
| `DJANGO_DEBUG` | `False` in production. Enables secure cookies when false. |
| `ALLOWED_HOSTS` | Comma-separated hosts, e.g. `linkgno.me,www.linkgno.me`. |
| `CSRF_TRUSTED_ORIGINS` | Comma-separated origins, e.g. `https://linkgno.me`. |
| `DATABASE_URL` | Postgres URL. Falls back to SQLite when unset. |
| `DATA_DIR` | Writable directory for the local link metadata cache. |
| `LINKGNOME_CACHE_PATH` | Path to the SQLite link metadata cache. |
| `POSTMARK_TOKEN` | Enables Postmark email delivery. |
| `DEFAULT_FROM_EMAIL` | Sender for magic links and welcome emails. |
| `STRIPE_SECRET_KEY` | Stripe API key. Billing is disabled when unset. |
| `STRIPE_WEBHOOK_SECRET` | Signing secret for `/stripe/webhook/`. |
| `OIDC_ENDPOINT` | OIDC issuer/base URL, default `https://auth.galaxybrain.co`. |
| `OIDC_CLIENT_ID` | Staff OIDC client ID (Pocket ID). |
| `OIDC_CLIENT_SECRET` | Staff OIDC client secret. |
| `OIDC_AUTHORIZATION_URL` | Optional explicit authorization endpoint. |
| `OIDC_TOKEN_URL` | Optional explicit token endpoint. |
| `OIDC_USERINFO_URL` | Optional explicit userinfo endpoint. |
| `OIDC_JWKS_URL` | Optional explicit JWKS URI. |
| `OIDC_ADMIN_GROUPS` | Comma-separated OIDC groups that grant Django staff/superuser, default `admins`. |

## Staff OIDC login

Staff sign in through Pocket ID / OIDC. Configure the app in the identity
provider with redirect URI `https://<app-host>/complete/oidc` (local:
`http://localhost:8000/complete/oidc`).

- Login URL: `/login/oidc` (no trailing slash)
- Callback URL: `/complete/oidc`
- `/admin/login/` redirects to the OIDC flow when `OIDC_CLIENT_ID` and
  `OIDC_CLIENT_SECRET` are set, and falls back to the Django admin login form
  otherwise.
- If the OIDC email matches an existing user, the login is associated with that
  account.
- Users in a group listed in `OIDC_ADMIN_GROUPS` (default `admins`) are granted
  `is_staff` and `is_superuser`; other OIDC users still log in normally.

## Billing

Plans are defined in `web/accounts/entitlements.py`:

- **Free** — 1 Mastodon + 1 Bluesky account, 24-hour feed.
- **Gnome** — unlimited accounts, 7d / 30d / all-time history.

`billing.Price` rows drive the pricing page. Prices are seeded at $5/month and
$48/year. To create matching Stripe Products/Prices and fill in
`stripe_price_id`:

```bash
cd web
uv run python manage.py sync_stripe_prices
```

Plan changes happen **only** through the verified Stripe webhook:

- `checkout.session.completed`
- `customer.subscription.created` / `updated` / `deleted`
- `invoice.paid` / `invoice.payment_failed`

The checkout success page never grants a plan. Register the webhook endpoint at
`https://<host>/stripe/webhook/` and set `STRIPE_WEBHOOK_SECRET`.

Before flipping to live keys, run the readiness check:

```bash
cd web
uv run python manage.py billing_readiness
```

It reports missing secrets, a non-Postgres database, unconfigured prices, and
email/domain problems without printing secret values.

## Tests

```bash
# library
uv run pytest tests/

# web
cd web
DJANGO_SECRET_KEY=test-key DJANGO_DEBUG=False \
  DATA_DIR=/tmp/linkgnome-test-data \
  LINKGNOME_CACHE_PATH=/tmp/linkgnome-test-cache.db \
  DJANGO_SETTINGS_MODULE=config.settings \
  uv run --with pytest --with pytest-django --with pytest-asyncio --with respx \
  pytest tests/
```

## Deploy

The web app deploys to Fly.io from `main` (see `.github/workflows/deploy-web.yml`).
The Docker build context is the repo root (`fly.toml` sets
`dockerfile = 'web/Dockerfile'`).

Before accepting live payments:

1. Confirm `DATABASE_URL` points at the production Postgres (currently Supabase).
   Fly has no SQLite volume, so the app must not fall back to SQLite.
2. Move `DJANGO_SECRET_KEY` and all Stripe/Postmark secrets to `fly secrets`.
3. Set `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, and `DEFAULT_FROM_EMAIL` for the
   production domain.
4. Run `sync_stripe_prices`, register the webhook, and verify checkout →
   cancel → downgrade end to end.
