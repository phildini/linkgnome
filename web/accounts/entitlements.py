"""Plan entitlements — the single source of truth for what each plan allows."""

from dataclasses import dataclass

FREE_PLAN = "free"
PAID_PLAN = "gnome"


@dataclass(frozen=True)
class PlanLimits:
    max_mastodon_accounts: int
    max_bluesky_accounts: int
    refresh_cooldown_seconds: int
    time_ranges: tuple[str, ...]


PLAN_LIMITS: dict[str, PlanLimits] = {
    FREE_PLAN: PlanLimits(
        max_mastodon_accounts=1,
        max_bluesky_accounts=1,
        refresh_cooldown_seconds=300,
        time_ranges=("24h",),
    ),
    PAID_PLAN: PlanLimits(
        max_mastodon_accounts=999,
        max_bluesky_accounts=999,
        refresh_cooldown_seconds=300,
        time_ranges=("24h", "7d", "30d", "all"),
    ),
}


def get_limits(plan: str | None) -> PlanLimits:
    """Return the limits for a plan, falling back to the free plan."""
    return PLAN_LIMITS.get(plan or FREE_PLAN, PLAN_LIMITS[FREE_PLAN])


def can_use_time_range(plan: str | None, time_range: str) -> bool:
    return time_range in get_limits(plan).time_ranges
