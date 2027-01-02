"""Feed views — landing, dashboard, HTMX endpoints."""
from collections import OrderedDict
from datetime import datetime, timedelta
from datetime import timezone as dt_tz

from accounts.entitlements import get_limits
from billing.models import Price
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone as django_tz
from django.views.decorators.http import require_POST
from django_q.tasks import async_task

from feeds.models import FeedFetchJob, ScoredLink

PAGE_SIZE = 25
REFRESH_WINDOW_MINUTES = 5

TIME_RANGES = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "all": None,
}


def _effective_time_range(user, requested: str) -> str:
    """Return the actual time range a user can access."""
    limits = get_limits(getattr(user, "plan", None))
    if requested in limits.time_ranges:
        return requested
    return "24h"


def _get_top_public_links():
    links = cache.get("top_public_links")
    if links is not None:
        return links

    cutoff = django_tz.now() - timedelta(hours=24)
    qs = ScoredLink.objects.filter(last_seen_at__gte=cutoff).order_by("-score")

    seen = OrderedDict()
    for sl in qs.iterator():
        if sl.url not in seen:
            seen[sl.url] = sl
        if len(seen) >= 25:
            break

    links = list(seen.values())
    cache.set("top_public_links", links, 60 * 15)
    return links


def landing(request):
    if request.user.is_authenticated:
        return redirect("feeds:dashboard")
    return render(request, "feeds/landing.html", {"public_links": _get_top_public_links()})


def pricing(request):
    prices = Price.objects.filter(active=True).order_by("amount_dollars")
    return render(request, "feeds/pricing.html", {"prices": prices})


def beta(request):
    return render(request, "feeds/beta.html")


def terms(request):
    return render(request, "feeds/legal/terms.html")


def privacy(request):
    return render(request, "feeds/legal/privacy.html")


def refunds(request):
    return render(request, "feeds/legal/refunds.html")


@login_required
def dashboard(request):
    user = request.user
    limits = get_limits(user.plan)
    platform = request.GET.get("platform", "all")
    time_range = _effective_time_range(user, request.GET.get("range", "24h"))
    links = _filter_links(user, platform, time_range)
    paginator = Paginator(links, PAGE_SIZE)
    page = paginator.get_page(request.GET.get("page", 1))

    refresh_ctx = _refresh_context(user)

    return render(request, "feeds/dashboard.html", {
        "links": page,
        "public_links": _get_top_public_links(),
        **refresh_ctx,
        "has_mastodon": user.mastodon_accounts.filter(is_active=True).exists(),
        "has_bluesky": user.bluesky_accounts.filter(is_active=True).exists(),
        "is_activated": user.is_fully_activated,
        "current_platform": platform,
        "current_range": time_range,
        "allowed_ranges": limits.time_ranges,
    })


@login_required
def feed_table(request):
    user = request.user
    limits = get_limits(user.plan)
    platform = request.GET.get("platform", "all")
    time_range = _effective_time_range(user, request.GET.get("range", "24h"))
    links = _filter_links(user, platform, time_range)
    paginator = Paginator(links, PAGE_SIZE)
    page = paginator.get_page(request.GET.get("page", 1))
    ctx = {
        "links": page,
        "current_platform": platform,
        "current_range": time_range,
        "allowed_ranges": limits.time_ranges,
    }

    if request.headers.get("HX-Request"):
        content = render(request, "feeds/feed_content.html", ctx)
        oob = render(request, "feeds/filter_oob.html", ctx)
        return HttpResponse(content.content + oob.content)

    return render(request, "feeds/feed_content.html", ctx)


def _filter_links(user, platform: str, time_range: str = "24h"):
    qs = ScoredLink.objects.filter(user=user)
    cutoff = TIME_RANGES.get(time_range)
    if cutoff:
        if time_range == "24h":
            qs = qs.filter(last_seen_at__gte=datetime.now(dt_tz.utc) - cutoff)
        else:
            qs = qs.filter(first_seen_at__gte=datetime.now(dt_tz.utc) - cutoff)
    if platform == "mastodon":
        qs = qs.filter(platform__icontains="mastodon")
    elif platform == "bluesky":
        qs = qs.filter(platform__icontains="bluesky")
    return qs.order_by("-score")


@login_required
@require_POST
def refresh_feeds(request):
    user = request.user
    can_refresh, cooldown_remaining = _check_cooldown(user)

    if not can_refresh:
        return render(request, "feeds/refresh_button.html", _refresh_context(user))

    user.last_refresh_at = django_tz.now()
    user.save(update_fields=["last_refresh_at"])

    async_task("feeds.tasks.fetch_user_feeds", user.id)

    response = render(request, "feeds/refresh_button.html", _refresh_context(user))
    response["HX-Trigger"] = "startPolling"
    return response


@login_required
def feed_status(request):
    user = request.user
    platform = request.GET.get("platform", "all")
    time_range = _effective_time_range(user, request.GET.get("range", "24h"))
    latest_job = (
        FeedFetchJob.objects.filter(user=user)
        .order_by("-requested_at")
        .first()
    )

    if latest_job and latest_job.status == "completed":
        links = _filter_links(user, platform, time_range)
        paginator = Paginator(links, PAGE_SIZE)
        page = paginator.get_page(1)
        limits = get_limits(user.plan)
        ctx = {
            "links": page,
            "current_platform": platform,
            "current_range": time_range,
            "allowed_ranges": limits.time_ranges,
        }
        content = render(request, "feeds/feed_content.html", ctx)
        oob = render(request, "feeds/filter_oob.html", ctx)
        return HttpResponse(content.content + oob.content)

    return HttpResponse(status=204)


@login_required
def refresh_button(request):
    user = request.user
    return render(request, "feeds/refresh_button.html", _refresh_context(user))


def _refresh_context(user):
    can_refresh, cooldown_remaining = _check_cooldown(user)
    return {
        "can_refresh": can_refresh,
        "cooldown_remaining": cooldown_remaining,
        "last_refresh_at": _last_refresh_at(user),
        "next_refresh_at": _next_predicted_refresh_at(user),
    }


def _last_refresh_at(user):
    candidates = []
    if user.last_refresh_at:
        candidates.append(user.last_refresh_at)
    latest_job = (
        FeedFetchJob.objects.filter(user=user)
        .order_by("-requested_at")
        .first()
    )
    if latest_job:
        candidates.append(latest_job.completed_at or latest_job.requested_at)
    return max(candidates) if candidates else None


def _next_predicted_refresh_at(user, now=None):
    now = now or django_tz.now()
    window_minute = (user.date_joined.minute // REFRESH_WINDOW_MINUTES) * REFRESH_WINDOW_MINUTES
    candidate = now.replace(minute=window_minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(hours=1)
    return candidate


def _check_cooldown(user):
    if not user.last_refresh_at:
        return True, 0
    elapsed = django_tz.now() - user.last_refresh_at
    cooldown = timedelta(seconds=user.refresh_cooldown_seconds)
    if elapsed >= cooldown:
        return True, 0
    remaining = int((cooldown - elapsed).total_seconds())
    return False, remaining
