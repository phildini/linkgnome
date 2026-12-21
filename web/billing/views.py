"""Billing views — Stripe Checkout and Billing Portal integration."""

import logging

from accounts.entitlements import PAID_PLAN
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render

from billing.models import Price

logger = logging.getLogger(__name__)


def _redirect_303(url: str) -> HttpResponseRedirect:
    response = HttpResponseRedirect(url)
    response.status_code = 303
    return response


def _stripe():
    import stripe

    stripe.api_key = settings.STRIPE_SECRET_KEY
    return stripe


@login_required
def create_checkout(request, price_id):
    user = request.user

    if user.plan == PAID_PLAN:
        messages.info(request, "You're already on the Gnome plan.")
        if user.stripe_customer_id:
            return redirect("billing:portal")
        return redirect("accounts:settings")

    price = get_object_or_404(Price, id=price_id, active=True)

    if not settings.STRIPE_SECRET_KEY:
        messages.error(request, "Billing is not configured yet. Please check back soon.")
        return redirect("feeds:pricing")

    if not price.stripe_price_id:
        messages.error(request, "This price is not configured yet. Check back soon.")
        return redirect("feeds:pricing")

    stripe = _stripe()

    checkout_kwargs = {
        "mode": "subscription",
        "line_items": [{"price": price.stripe_price_id, "quantity": 1}],
        "client_reference_id": str(user.id),
        "metadata": {"user_id": str(user.id)},
        "subscription_data": {"metadata": {"user_id": str(user.id)}},
        "success_url": request.build_absolute_uri(
            "/billing/success/?session_id={CHECKOUT_SESSION_ID}"
        ),
        "cancel_url": request.build_absolute_uri("/billing/cancel/"),
    }
    if user.stripe_customer_id:
        checkout_kwargs["customer"] = user.stripe_customer_id
    else:
        checkout_kwargs["customer_email"] = user.email

    try:
        session = stripe.checkout.Session.create(**checkout_kwargs)
        return _redirect_303(session.url)
    except Exception:
        logger.exception("Failed to create Stripe checkout session")
        messages.error(request, "Could not start checkout. Please try again.")
        return redirect("feeds:pricing")


@login_required
def checkout_success(request):
    """Show a confirmation page. Activation only happens via webhook."""
    return render(request, "billing/success.html")


@login_required
def checkout_cancel(request):
    messages.info(request, "Checkout cancelled. You're still on the Free plan.")
    return redirect("feeds:pricing")


@login_required
def billing_portal(request):
    user = request.user
    if not settings.STRIPE_SECRET_KEY or not user.stripe_customer_id:
        messages.info(request, "No billing account found yet.")
        return redirect("feeds:pricing")

    stripe = _stripe()
    try:
        session = stripe.billing_portal.Session.create(
            customer=user.stripe_customer_id,
            return_url=request.build_absolute_uri("/accounts/settings/"),
        )
        return _redirect_303(session.url)
    except Exception:
        logger.exception("Failed to create Stripe billing portal session")
        messages.error(request, "Could not open billing management. Please try again.")
        return redirect("accounts:settings")
