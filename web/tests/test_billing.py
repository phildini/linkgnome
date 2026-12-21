"""Tests for Stripe billing views, webhook handling, and plan state."""

from unittest.mock import patch

import stripe
from accounts.models import BlueskyAccount, MastodonAccount, User
from billing.models import Price, StripeEvent
from billing.stripe_utils import obj_get, obj_metadata
from django.test import TestCase, override_settings
from django.urls import reverse


def make_user(**kwargs):
    user = User.objects.create_user(
        username=kwargs.pop("username", "billing_user"),
        email=kwargs.pop("email", "billing@example.com"),
        password="x",
    )
    for key, value in kwargs.items():
        setattr(user, key, value)
    user.save()
    return user


class StripeObjectAccessTest(TestCase):
    def test_obj_helpers_handle_stripe_objects(self):
        event = stripe.Event.construct_from({
            "id": "evt_obj",
            "type": "checkout.session.completed",
            "data": {"object": {
                "customer": "cus_obj",
                "subscription": "sub_obj",
                "metadata": {"user_id": "7"},
            }},
        }, "sk_test_123")
        assert obj_get(event, "type") == "checkout.session.completed"
        session = obj_get(event, "data")["object"]
        assert obj_get(session, "customer") == "cus_obj"
        assert obj_metadata(session)["user_id"] == "7"

    def test_price_metadata_is_readable(self):
        price = stripe.Price.construct_from({
            "id": "price_obj",
            "metadata": {"linkgnome_price_id": "2"},
            "recurring": {"interval": "year"},
        }, "sk_test_123")
        assert obj_metadata(price)["linkgnome_price_id"] == "2"


@override_settings(STRIPE_SECRET_KEY="sk_test_123")
class CheckoutViewTest(TestCase):
    def setUp(self):
        self.user = make_user()
        self.price = Price.objects.create(
            name="Gnome", amount_dollars=5, interval="month",
            stripe_price_id="price_test_123",
        )
        self.client.force_login(self.user)

    def test_checkout_requires_login(self):
        self.client.logout()
        response = self.client.get(
            reverse("billing:create_checkout", args=[self.price.id])
        )
        assert response.status_code == 302
        assert "/accounts/login/" in response.url

    def test_checkout_missing_price_id_is_handled(self):
        self.price.stripe_price_id = ""
        self.price.save(update_fields=["stripe_price_id"])
        response = self.client.get(
            reverse("billing:create_checkout", args=[self.price.id])
        )
        assert response.status_code == 302
        assert response.url == reverse("feeds:pricing")

    def test_paid_user_is_sent_to_portal(self):
        self.user.plan = "gnome"
        self.user.stripe_customer_id = "cus_existing"
        self.user.save()
        response = self.client.get(
            reverse("billing:create_checkout", args=[self.price.id])
        )
        assert response.status_code == 302
        assert response.url == reverse("billing:portal")

    @patch("stripe.checkout.Session.create")
    def test_checkout_creates_session_with_user_metadata(self, create):
        create.return_value.url = "https://checkout.stripe.test/session"
        response = self.client.get(
            reverse("billing:create_checkout", args=[self.price.id])
        )
        assert response.status_code == 303
        assert response.url == "https://checkout.stripe.test/session"
        kwargs = create.call_args.kwargs
        assert kwargs["client_reference_id"] == str(self.user.id)
        assert kwargs["metadata"]["user_id"] == str(self.user.id)
        assert kwargs["line_items"][0]["price"] == "price_test_123"

    def test_success_page_does_not_grant_plan(self):
        response = self.client.get(reverse("billing:success"))
        assert response.status_code == 200
        self.user.refresh_from_db()
        assert self.user.plan == "free"


@override_settings(STRIPE_SECRET_KEY="sk_test_123", STRIPE_WEBHOOK_SECRET="whsec_test")
class WebhookTest(TestCase):
    url = "/stripe/webhook/"

    def _post(self, event):
        with patch("billing.webhook._construct_event", return_value=event):
            return self.client.post(
                self.url, data="{}", content_type="application/json",
                HTTP_STRIPE_SIGNATURE="t=1,v1=test",
            )

    def test_invalid_signature_returns_400(self):
        with patch("billing.webhook._construct_event", side_effect=ValueError("bad")):
            response = self.client.post(
                self.url, data="{}", content_type="application/json",
            )
        assert response.status_code == 400

    def test_checkout_completed_activates_plan(self):
        user = make_user(username="upgrade_me")
        event = {
            "id": "evt_checkout_1",
            "type": "checkout.session.completed",
            "data": {"object": {
                "id": "cs_1",
                "client_reference_id": str(user.id),
                "customer": "cus_123",
                "subscription": "sub_123",
            }},
        }
        response = self._post(event)
        assert response.status_code == 200
        user.refresh_from_db()
        assert user.plan == "gnome"
        assert user.subscription_status == "active"
        assert user.stripe_customer_id == "cus_123"
        assert user.stripe_subscription_id == "sub_123"

    def test_checkout_completed_with_stripe_object_activates_plan(self):
        user = make_user(username="stripe_obj_user")
        event = stripe.Event.construct_from({
            "id": "evt_stripe_obj",
            "type": "checkout.session.completed",
            "data": {"object": {
                "client_reference_id": str(user.id),
                "customer": "cus_stripe_obj",
                "subscription": "sub_stripe_obj",
            }},
        }, "sk_test_123")
        with patch("billing.webhook._construct_event", return_value=event):
            response = self.client.post(
                self.url, data="{}", content_type="application/json",
                HTTP_STRIPE_SIGNATURE="t=1,v1=test",
            )
        assert response.status_code == 200
        user.refresh_from_db()
        assert user.plan == "gnome"
        assert user.stripe_customer_id == "cus_stripe_obj"

    def test_unpaid_checkout_does_not_grant_access(self):
        user = make_user(username="pending_payment")
        event = {
            "id": "evt_checkout_unpaid",
            "type": "checkout.session.completed",
            "data": {"object": {
                "client_reference_id": str(user.id),
                "customer": "cus_pending",
                "subscription": "sub_pending",
                "payment_status": "unpaid",
            }},
        }
        response = self._post(event)
        assert response.status_code == 200
        user.refresh_from_db()
        assert user.plan == "free"
        assert user.stripe_subscription_id == "sub_pending"

    def test_incomplete_subscription_does_not_grant_access(self):
        user = make_user(username="incomplete_sub")
        event = {
            "id": "evt_incomplete_1",
            "type": "customer.subscription.created",
            "data": {"object": {
                "id": "sub_incomplete",
                "customer": "cus_incomplete",
                "status": "incomplete",
                "metadata": {"user_id": str(user.id)},
            }},
        }
        response = self._post(event)
        assert response.status_code == 200
        user.refresh_from_db()
        assert user.plan == "free"

    def test_duplicate_event_is_idempotent(self):
        user = make_user(username="dupe_user")
        event = {
            "id": "evt_dupe_1",
            "type": "checkout.session.completed",
            "data": {"object": {
                "client_reference_id": str(user.id),
                "customer": "cus_dupe",
                "subscription": "sub_dupe",
            }},
        }
        self._post(event)
        self._post(event)
        assert StripeEvent.objects.filter(event_id="evt_dupe_1").count() == 1

    def test_subscription_deleted_downgrades_and_freezes_accounts(self):
        user = make_user(
            username="cancel_me", plan="gnome", subscription_status="active",
            stripe_customer_id="cus_cancel", stripe_subscription_id="sub_cancel",
        )
        MastodonAccount.objects.create(
            user=user, instance_url="https://a", access_token="t1",
            mastodon_user_id="1", mastodon_username="u1",
        )
        MastodonAccount.objects.create(
            user=user, instance_url="https://b", access_token="t2",
            mastodon_user_id="2", mastodon_username="u2",
        )
        BlueskyAccount.objects.create(
            user=user, handle="a.bsky.social", app_password="p1", did="did:1",
        )

        event = {
            "id": "evt_delete_1",
            "type": "customer.subscription.deleted",
            "data": {"object": {
                "id": "sub_cancel",
                "customer": "cus_cancel",
                "status": "canceled",
            }},
        }
        response = self._post(event)
        assert response.status_code == 200
        user.refresh_from_db()
        assert user.plan == "free"
        assert user.subscription_status == "canceled"
        assert user.mastodon_accounts.filter(is_active=True).count() == 1
        assert user.bluesky_accounts.filter(is_active=True).count() == 1

    def test_failed_payment_marks_past_due(self):
        user = make_user(
            username="past_due", plan="gnome", subscription_status="active",
            stripe_subscription_id="sub_due",
        )
        event = {
            "id": "evt_fail_1",
            "type": "invoice.payment_failed",
            "data": {"object": {
                "subscription": "sub_due",
                "customer": "cus_due",
            }},
        }
        response = self._post(event)
        assert response.status_code == 200
        user.refresh_from_db()
        assert user.plan == "gnome"
        assert user.subscription_status == "past_due"

    def test_paid_invoice_restores_active(self):
        user = make_user(
            username="recovered", plan="gnome", subscription_status="past_due",
            stripe_subscription_id="sub_paid",
        )
        event = {
            "id": "evt_paid_1",
            "type": "invoice.paid",
            "data": {"object": {
                "subscription": "sub_paid",
                "customer": "cus_paid",
            }},
        }
        response = self._post(event)
        assert response.status_code == 200
        user.refresh_from_db()
        assert user.subscription_status == "active"


@override_settings(STRIPE_SECRET_KEY="sk_test_123")
class BillingPortalTest(TestCase):
    def test_portal_requires_customer(self):
        user = make_user(username="no_customer")
        self.client.force_login(user)
        response = self.client.get(reverse("billing:portal"))
        assert response.status_code == 302
        assert response.url == reverse("feeds:pricing")

    @patch("stripe.billing_portal.Session.create")
    def test_portal_redirects_to_stripe(self, create):
        user = make_user(username="with_customer", stripe_customer_id="cus_portal")
        self.client.force_login(user)
        create.return_value.url = "https://billing.stripe.test/session"
        response = self.client.get(reverse("billing:portal"))
        assert response.status_code == 303
        assert response.url == "https://billing.stripe.test/session"
        assert create.call_args.kwargs["customer"] == "cus_portal"
