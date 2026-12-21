"""Billing services — translate Stripe objects into user plan state.

Only verified webhook events should call into this module. The checkout
success page must never grant a plan.
"""

import logging
from datetime import datetime, timezone

from accounts.entitlements import FREE_PLAN, PAID_PLAN, get_limits
from accounts.models import User

from billing.stripe_utils import obj_get, obj_metadata

logger = logging.getLogger(__name__)


def _from_timestamp(value):
    if value in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (TypeError, ValueError):
        return None


def _metadata_value(obj, key):
    return obj_metadata(obj).get(key)


def find_user_for_session(session):
    user_id = obj_get(session, "client_reference_id") or _metadata_value(session, "user_id")
    if not user_id:
        return None
    try:
        return User.objects.filter(id=int(user_id)).first()
    except (TypeError, ValueError):
        return None


def find_user_for_subscription(subscription):
    user_id = _metadata_value(subscription, "user_id")
    if user_id:
        user = User.objects.filter(id=user_id).first()
        if user:
            return user

    customer_id = obj_get(subscription, "customer")
    if customer_id:
        user = User.objects.filter(stripe_customer_id=customer_id).first()
        if user:
            return user

    subscription_id = obj_get(subscription, "id")
    if subscription_id:
        return User.objects.filter(stripe_subscription_id=subscription_id).first()
    return None


def find_user_for_invoice(invoice):
    subscription_id = obj_get(invoice, "subscription")
    if subscription_id:
        user = User.objects.filter(stripe_subscription_id=subscription_id).first()
        if user:
            return user
    customer_id = obj_get(invoice, "customer")
    if customer_id:
        return User.objects.filter(stripe_customer_id=customer_id).first()
    return None


def _set_paid(user, *, status, customer_id=None, subscription_id=None,
              current_period_end=None, cancel_at_period_end=None):
    fields = ["plan", "subscription_status"]
    user.plan = PAID_PLAN
    user.subscription_status = status

    if customer_id:
        user.stripe_customer_id = customer_id
        fields.append("stripe_customer_id")
    if subscription_id:
        user.stripe_subscription_id = subscription_id
        fields.append("stripe_subscription_id")
    if current_period_end is not None:
        user.current_period_end = current_period_end
        fields.append("current_period_end")
    if cancel_at_period_end is not None:
        user.cancel_at_period_end = cancel_at_period_end
        fields.append("cancel_at_period_end")

    user.save(update_fields=fields)
    logger.info("User %s is now on the %s plan (%s)", user.id, PAID_PLAN, status)


def activate_from_checkout(user, session):
    """Grant access after checkout.session.completed (webhook-only)."""
    payment_status = obj_get(session, "payment_status")
    if payment_status and payment_status not in {"paid", "no_payment_required"}:
        # Async payment methods can complete checkout before funds settle.
        # Store identifiers and let subscription events grant access.
        fields = []
        customer_id = obj_get(session, "customer")
        subscription_id = obj_get(session, "subscription")
        if customer_id:
            user.stripe_customer_id = customer_id
            fields.append("stripe_customer_id")
        if subscription_id:
            user.stripe_subscription_id = subscription_id
            fields.append("stripe_subscription_id")
        if fields:
            user.save(update_fields=fields)
        logger.info(
            "Checkout for user %s completed with payment_status=%s; awaiting settlement",
            user.id,
            payment_status,
        )
        return

    _set_paid(
        user,
        status="active",
        customer_id=obj_get(session, "customer") or None,
        subscription_id=obj_get(session, "subscription") or None,
    )


SUBSCRIPTION_STATUS_MAP = {
    "active": "active",
    "trialing": "trialing",
    "past_due": "past_due",
    "incomplete": "past_due",
    "paused": "past_due",
    "unpaid": "canceled",
    "incomplete_expired": "canceled",
    "canceled": "canceled",
}


def sync_subscription(user, subscription):
    """Reconcile a user's plan from a Stripe subscription object."""
    raw_status = obj_get(subscription, "status", "") or ""
    status = SUBSCRIPTION_STATUS_MAP.get(raw_status, "past_due")

    if status == "canceled":
        downgrade_user(user)
        return

    if status not in {"active", "trialing"} and user.plan != PAID_PLAN:
        # Incomplete or unpaid subscriptions must never grant a free user access.
        logger.info(
            "Ignoring %s subscription for free user %s", raw_status, user.id
        )
        return

    _set_paid(
        user,
        status=status,
        customer_id=obj_get(subscription, "customer") or None,
        subscription_id=obj_get(subscription, "id") or None,
        current_period_end=_from_timestamp(obj_get(subscription, "current_period_end")),
        cancel_at_period_end=bool(obj_get(subscription, "cancel_at_period_end")),
    )


def mark_payment_failed(user):
    if user.plan != PAID_PLAN:
        return
    user.subscription_status = "past_due"
    user.save(update_fields=["subscription_status"])
    logger.info("User %s is past due", user.id)


def mark_payment_succeeded(user):
    if user.plan != PAID_PLAN:
        return
    if user.subscription_status in {"past_due", "trialing", "active"}:
        user.subscription_status = "active"
        user.save(update_fields=["subscription_status"])
        logger.info("User %s payment succeeded", user.id)


def downgrade_user(user):
    """Return a user to the free plan and freeze accounts above the limit."""
    user.plan = FREE_PLAN
    user.subscription_status = "canceled"
    user.stripe_subscription_id = ""
    user.cancel_at_period_end = False
    user.current_period_end = None
    user.save(update_fields=[
        "plan",
        "subscription_status",
        "stripe_subscription_id",
        "cancel_at_period_end",
        "current_period_end",
    ])
    freeze_excess_accounts(user)
    logger.info("User %s downgraded to free plan", user.id)


def freeze_excess_accounts(user):
    """Keep the oldest accounts active and freeze the rest for the free plan."""
    limits = get_limits(FREE_PLAN)
    account_sets = (
        (user.mastodon_accounts, limits.max_mastodon_accounts),
        (user.bluesky_accounts, limits.max_bluesky_accounts),
    )
    for accounts, limit in account_sets:
        active = list(accounts.filter(is_active=True).order_by("created_at", "id"))
        for account in active[limit:]:
            account.is_active = False
            account.save(update_fields=["is_active"])
