# Localize displayed times to the viewing user

- **Date:** 2026-12-30
- **App:** LinkGnome — `linkgnome/web`
- **Size:** small
- **Status:** approved — implemented

## Intent & why

Every timestamp the UI renders — "Last refresh", "Next predicted refresh", "Time posted" — is formatted
server-side by Django's `date` filter. `config/settings.py` never sets `TIME_ZONE`, so Django uses its
built-in default, `America/Chicago`. Every viewer therefore sees Central time regardless of where they are;
a viewer two zones behind Central (e.g. US Pacific in winter) reads a clock that is two hours ahead and
appears to be in the future. The goal is to render each viewer's times in that viewer's own timezone.

## Goals

- Times shown to any viewer (authenticated or anonymous) appear in that viewer's browser timezone.
- The HTMX-rendered refresh control and link cards come back already localized, not just the first page.
- Small, low-risk change: no model, migration, or database changes.

## Non-goals

- Not switching to relative time ("2 hours ago") — that is a UX change beyond this ask.
- Not localizing the Django admin, emails, or non-HTML output.
- Not adding a per-user timezone profile/setting (no user-model change, no settings UI).

## Constraints

- The viewer's timezone is only known to the browser; HTTP does not carry it. Any correct fix needs a
  small amount of client JS to read it (`Intl.DateTimeFormat().resolvedOptions().timeZone`).
- `USE_TZ` is on (Django 5.1 default) and datetimes are stored in UTC, so only display conversion is in
  play — storage is untouched.
- The refresh control is re-rendered via HTMX (on swap, and every 5s during cooldown); the fix must work
  for server-rendered partials, not just the initial page.

## Approaches considered

1. **Client-side rewrite only.** A small script rewrites each `<time>` element's text in the viewer's zone
   on load and after HTMX swaps. No server change. Rejected as the primary approach: the server-rendered
   HTML (including HTMX-swapped partials) stays in the fallback zone, so it patches the symptom rather than
   the source.
2. **Cookie + timezone middleware — chosen.** JS stores the viewer's IANA timezone in a cookie; a small
   middleware activates it per request with `django.utils.timezone.activate()`. The `date`/`time` filters are
   registered `expects_localtime=True`, so the template engine converts values via `template_localtime()` →
   `localtime()` → `get_current_timezone()`. With a zone activated, existing templates render in the
   viewer's zone with **no template changes**, and HTMX partials come back already localized.
3. **Per-user timezone profile field.** Store a `timezone` on the user model and activate it in middleware.
   Rejected: needs a migration + settings UI, does not auto-detect, and does not help anonymous visitors.

The user chose (2): correct server-rendered HTML, the idiomatic Django way, at the cost of a cookie and a
middleware, plus an accepted first-visit fallback (see below).

## The how (my calls — correct me)

- **Cookie.** On every page load, JS sets `tz=<IANA name>` via `document.cookie`: `path=/`,
  `max-age=31536000` (~1 year), `SameSite=Lax`, and `Secure` only when `DEBUG` is false. The server reads it
  with `request.COOKIES`. (Cookie name and lifetime are my calls.)
- **Middleware.** A new `TimezoneMiddleware` (e.g. `web/config/middleware.py`): read
  `request.COOKIES.get("tz")`, validate it against `zoneinfo.available_timezones()`, then
  `timezone.activate(zoneinfo.ZoneInfo(name))`; on a missing/invalid value, `timezone.deactivate()`.
  Register it in `MIDDLEWARE` (after `SessionMiddleware` is a safe convention; it must run before views
  render). It only reads a cookie, so placement is flexible.
- **Templates.** No changes required — `{{ x|date:... }}` already respects the activated zone.
- **Fallback zone (optional, your call).** `TIME_ZONE` is currently unset (implicit `America/Chicago`).
  Setting `TIME_ZONE = "UTC"` would make the no-cookie/no-JS fallback explicit and neutral, but it changes
  the first-render/no-JS display from Central to UTC. I would leave it as-is unless you want the fallback
  to be predictable.

## Known behavior (accepted)

The very first page render happens before the cookie exists, so it shows the fallback zone. The cookie is
set during that page load; from the next render onward (navigation or HTMX swap) times appear in the
viewer's zone. There is no client-side rewrite, so the current page is not re-rendered in place. If you want
the current page correct immediately too, we can add a small client-side rewrite on top (the "both"
variant) — say the word.

## Left to the builder / plan

- Exact cookie flags (e.g. whether to set `HttpOnly`), middleware placement, and whether to skip re-setting
  the cookie when it is already present.
- Whether to include the `TIME_ZONE = "UTC"` fallback change.
- Branch/worktree strategy — see the workspace note below.
- Tests: middleware activates a valid zone, falls back on missing/invalid; the cookie-setting JS is present
  on pages.

## Workspace note (needs your input)

The `linkgnome` repo is currently on branch `fix/remove-stale-public-feed-schedule` with uncommitted edits
to four files, and this session's working directory is an empty, non-git folder. Before implementing, we
should pick a clean home for this change — a new branch off the default branch, or a dedicated git worktree
— so we do not disturb that in-progress work.