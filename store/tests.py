import hashlib
import hmac
import json
import time
import uuid
from types import SimpleNamespace
from unittest.mock import patch
from django.core import mail
from django.test import Client, TestCase, override_settings
from .models import Order, OrderNotification
from .order_emails import send_pending_notifications


@override_settings(
    STRIPE_SECRET_KEY="sk_test_unittest", STRIPE_WEBHOOK_SECRET="whsec_unittest",
    STRIPE_ALLOW_LIVE=False, STORE_ORDER_EMAIL="owner@example.com",
    STORE_CUSTOMER_EMAILS=False, STORE_CURRENCY="usd", STORE_SHIPPING_COUNTRIES=["US"],
    SITE_URL="http://testserver", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class CheckoutTests(TestCase):
    def setUp(self):
        self.attempt = str(uuid.uuid4())
        mocker = patch("store.payments.stripe.StripeClient")
        self.gateway = mocker.start()
        self.addCleanup(mocker.stop)
        self.sessions = self.gateway.return_value.v1.checkout.sessions
        self.session = SimpleNamespace(id="cs_test_order", status="open", url="https://checkout.stripe.com/test")
        self.sessions.create.return_value = self.session
        self.sessions.retrieve.return_value = self.session

    def checkout(self, items=None, client=None):
        return (client or self.client).post("/api/checkout/", {
            "items": items if items is not None else [{"sku": "shampoo", "quantity": 2}],
            "attempt_id": self.attempt,
        }, content_type="application/json")

    def event_for(self, order, **overrides):
        obj = {
            "id": order.stripe_session_id, "object": "checkout.session", "mode": "payment",
            "status": "complete", "payment_status": "paid", "amount_total": order.amount_total,
            "currency": "usd", "livemode": False, "client_reference_id": str(order.id),
            "metadata": {"order_id": str(order.id)}, "payment_intent": "pi_test_order",
            "customer_details": {"email": "buyer@example.com", "name": "Test Buyer"},
            "collected_information": {"shipping_details": {"name": "Test Buyer", "address": {
                "line1": "123 Test Street", "city": "Denver", "state": "CO", "postal_code": "80201", "country": "US",
            }}},
        }
        obj.update(overrides)
        return {"id": "evt_test_order", "object": "event", "type": "checkout.session.completed",
                "livemode": False, "data": {"object": obj}}

    def webhook(self, event, signed=True):
        body = json.dumps(event)
        timestamp = int(time.time())
        signature = hmac.new(b"whsec_unittest", f"{timestamp}.{body}".encode(), hashlib.sha256).hexdigest()
        return self.client.post("/api/stripe/webhook/", body, content_type="application/json",
                                HTTP_STRIPE_SIGNATURE=f"t={timestamp},v1={signature if signed else 'wrong'}")

    def test_checkout_ignores_browser_prices(self):
        response = self.checkout([{"sku": "shampoo", "quantity": 2, "unit_amount": 1, "price": 0}])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Order.objects.get().amount_total, 2800)
        params = self.sessions.create.call_args.args[0]
        self.assertEqual(params["line_items"][0]["price_data"]["unit_amount"], 1400)
        self.assertEqual(params["shipping_address_collection"], {"allowed_countries": ["US"]})
        self.assertEqual(len(mail.outbox), 0)

    def test_checkout_retry_reuses_order_and_session(self):
        self.checkout()
        self.checkout()
        self.assertEqual(Order.objects.count(), 1)
        self.sessions.create.assert_called_once()
        self.sessions.retrieve.assert_called_once()

    def test_reusing_attempt_for_changed_cart_is_rejected(self):
        self.checkout()
        self.assertEqual(self.checkout([{"sku": "soap-small", "quantity": 1}]).status_code, 409)

    def test_invalid_carts_rejected_before_stripe(self):
        for items in ([], [{"sku": "unknown", "quantity": 1}], [{"sku": "shampoo", "quantity": True}],
                      [{"sku": "shampoo", "quantity": -1}], [{"sku": "shampoo", "quantity": 21}],
                      [{"sku": "shampoo", "quantity": 1.2}], [None],
                      [{"sku": "shampoo", "quantity": 1}] * 2):
            with self.subTest(items=items):
                self.assertEqual(self.checkout(items).status_code, 400)
        self.gateway.assert_not_called()
        self.assertEqual(Order.objects.count(), 0)

    def test_checkout_requires_csrf(self):
        self.assertEqual(self.checkout(client=Client(enforce_csrf_checks=True)).status_code, 403)

    @override_settings(STRIPE_SECRET_KEY="")
    def test_missing_config_returns_unavailable(self):
        self.assertEqual(self.checkout().status_code, 503)
        self.assertFalse(Order.objects.exists())

    @override_settings(STRIPE_SECRET_KEY="sk_live_unittest")
    def test_live_key_is_blocked(self):
        self.assertEqual(self.checkout().status_code, 503)
        self.gateway.assert_not_called()

    def test_paid_webhook_saves_address_and_emails_once(self):
        self.checkout()
        order = Order.objects.get()
        event = self.event_for(order)
        self.assertEqual(self.webhook(event).status_code, 200)
        event["id"] = "evt_second_delivery"
        self.assertEqual(self.webhook(event).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, "paid")
        self.assertEqual(order.shipping_details["address"]["city"], "Denver")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["owner@example.com"])
        self.assertIn("$28.00 USD", mail.outbox[0].body)
        self.assertIn("123 Test Street", mail.outbox[0].body)
        self.assertIn("[TEST]", mail.outbox[0].subject)

    def test_unsigned_webhook_is_rejected(self):
        self.checkout()
        order = Order.objects.get()
        self.assertEqual(self.webhook(self.event_for(order), signed=False).status_code, 400)
        order.refresh_from_db()
        self.assertEqual(order.status, "pending")
        self.assertFalse(OrderNotification.objects.exists())

    def test_unpaid_event_does_not_fulfill(self):
        self.checkout()
        order = Order.objects.get()
        self.assertEqual(self.webhook(self.event_for(order, payment_status="unpaid")).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, "pending")
        self.assertFalse(OrderNotification.objects.exists())

    def test_mismatched_payment_rejected(self):
        self.checkout()
        order = Order.objects.get()
        for changes in ({"amount_total": 1}, {"currency": "eur"}, {"id": "cs_different"}, {"livemode": True}):
            self.assertEqual(self.webhook(self.event_for(order, **changes)).status_code, 400)
        order.refresh_from_db()
        self.assertEqual(order.status, "pending")
        self.assertFalse(OrderNotification.objects.exists())

    def test_email_failure_retains_paid_order_and_retries(self):
        self.checkout()
        event = self.event_for(Order.objects.get())
        with patch("store.order_emails.EmailMessage.send", side_effect=OSError("SMTP unavailable")):
            self.assertEqual(self.webhook(event).status_code, 503)
        self.assertEqual(Order.objects.get().status, "paid")
        self.assertIsNone(OrderNotification.objects.get().sent_at)
        self.assertEqual(self.webhook(event).status_code, 200)
        self.assertIsNotNone(OrderNotification.objects.get().sent_at)
        self.assertEqual(send_pending_notifications(), (0, 0))
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(STORE_CUSTOMER_EMAILS=True)
    def test_customer_confirmation_when_enabled(self):
        self.checkout()
        self.webhook(self.event_for(Order.objects.get()))
        self.assertEqual({m.to[0] for m in mail.outbox}, {"buyer@example.com", "owner@example.com"})

    def test_success_page_cannot_mark_paid_or_expose_another_order(self):
        self.checkout()
        url = "/checkout/success/?session_id=cs_test_order"
        self.assertContains(self.client.get(url), "Confirming your payment")
        self.assertEqual(Order.objects.get().status, "pending")
        self.assertContains(Client().get(url), "Order status unavailable")
        self.assertEqual(Client().get("/api/checkout/status/?session_id=cs_test_order").status_code, 404)
        self.assertEqual(len(mail.outbox), 0)

    def test_late_expired_event_cannot_downgrade_paid_order(self):
        self.checkout()
        event = self.event_for(Order.objects.get())
        self.webhook(event)
        event["type"] = "checkout.session.expired"
        self.webhook(event)
        self.assertEqual(Order.objects.get().status, "paid")

    def test_home_includes_catalog_csrf_and_static_assets(self):
        response = self.client.get("/")
        self.assertContains(response, 'id="checkoutCatalog"')
        self.assertContains(response, "CA Natural Honey Conditioner")
        self.assertContains(response, "/static/store/cart.js")
        self.assertIn("csrftoken", response.cookies)

    def test_conditioner_checkout_and_payment(self):
        response = self.checkout([{"sku": "conditioner", "quantity": 2, "unit_amount": 1},
                                  {"sku": "soap-small", "quantity": 1}])
        self.assertEqual(response.status_code, 200)
        order = Order.objects.get()
        self.assertEqual(order.amount_total, 3600)
        line = self.sessions.create.call_args.args[0]["line_items"][0]
        self.assertEqual(line["quantity"], 2)
        self.assertEqual(line["price_data"]["unit_amount"], 1400)
        self.assertEqual(line["price_data"]["currency"], "usd")
        self.assertEqual(line["price_data"]["product_data"]["name"], "CA Natural Honey Conditioner")
        self.assertEqual(self.webhook(self.event_for(order)).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertFalse(order.livemode)

    def test_retired_elixir_cannot_be_ordered(self):
        self.assertNotContains(self.client.get("/"), "elixir")
        self.assertEqual(self.checkout([{"sku": "elixir", "quantity": 1}]).status_code, 400)
        self.sessions.create.assert_not_called()
        self.assertFalse(Order.objects.exists())
