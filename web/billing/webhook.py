"""Stripe webhook handler.

This is the only place a paid plan may be granted or revoked. The endpoint
verifies the Stripe signature, dedupes events, and reconciles user state from
the Stripe objects themselves.
"""

import logging

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from billing import services
from billing.models import StripeEvent
from billing.stripe_utils import obj_get

logger = logging.getLogger(__name__)


class _MissingSignatureError(Exception):
    """Stand-in when the installed Stripe SDK has no signature error class."""


def _signature_error_class():
    import stripe

    return getattr(stripe, "SignatureVerificationError", _MissingSignatureError)


def _construct_event(payload, sig_header):
    import stripe

    stripe.api_key = settings.STRIPE_SECRET_KEY
    return stripe.Webhook.construct_event(
        payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
    )


def _dispatch(event):
    event_type = obj_get(event, "type", "")
    data = obj_get(event, "data", {})
    obj = obj_get(data, "object", {})

    if event_type in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
    }:
        user = services.find_user_for_session(obj)
        if user:
            services.activate_from_checkout(user, obj)
        else:
            logger.warning("Checkout session has no matching user: %s", obj_get(obj, "id"))

    elif event_type == "checkout.session.async_payment_failed":
        user = services.find_user_for_session(obj)
        if user:
            services.mark_payment_failed(user)

    elif event_type.startswith("customer.subscription."):
        user = services.find_user_for_subscription(obj)
        if user:
            services.sync_subscription(user, obj)
        else:
            logger.warning("Subscription has no matching user: %s", obj_get(obj, "id"))

    elif event_type == "invoice.paid":
        user = services.find_user_for_invoice(obj)
        if user:
            services.mark_payment_succeeded(user)

    elif event_type == "invoice.payment_failed":
        user = services.find_user_for_invoice(obj)
        if user:
            services.mark_payment_failed(user)

    else:
        logger.info("Ignoring Stripe event type %s", event_type)


@csrf_exempt
@require_POST
def stripe_webhook(request):
    if not settings.STRIPE_WEBHOOK_SECRET:
        logger.error("STRIPE_WEBHOOK_SECRET is not configured")
        return HttpResponse(status=503)

    try:
        event = _construct_event(
            request.body, request.META.get("HTTP_STRIPE_SIGNATURE", "")
        )
    except (ValueError, _signature_error_class()) as e:
        logger.warning("Invalid Stripe webhook signature: %s", e)
        return HttpResponse(status=400)

    event_id = obj_get(event, "id") or ""
    event_type = obj_get(event, "type", "")

    if not event_id:
        _dispatch(event)
        return HttpResponse(status=200)

    record, created = StripeEvent.objects.get_or_create(
        event_id=event_id,
        defaults={"event_type": event_type},
    )
    if not created:
        logger.info("Skipping already-processed Stripe event %s", event_id)
        return HttpResponse(status=200)

    try:
        _dispatch(event)
    except Exception:
        record.delete()
        logger.exception("Failed to process Stripe event %s", event_id)
        return HttpResponse(status=500)

    return HttpResponse(status=200)
