import json
import logging
import uuid

import stripe
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import JsonResponse, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_GET

from .catalog import resolve_cart
from .models import Order
from .order_emails import queue_order_emails, send_pending_notifications

logger = logging.getLogger(__name__)


def payment_client():
    key = settings.STRIPE_SECRET_KEY
    if not key or not settings.STRIPE_WEBHOOK_SECRET or not settings.STORE_ORDER_EMAIL:
        raise ImproperlyConfigured("Stripe and the order email must be configured.")
    try:
        validate_email(settings.STORE_ORDER_EMAIL)
    except ValidationError as exc:
        raise ImproperlyConfigured("Invalid order email address.") from exc
    is_live = key.startswith(("sk_live_", "rk_live_"))
    if is_live and not settings.STRIPE_ALLOW_LIVE:
        raise ImproperlyConfigured("Live payments have not been enabled.")
    if not is_live and not key.startswith(("sk_test_", "rk_test_")):
        raise ImproperlyConfigured("Use a Stripe sandbox secret key.")
    if is_live and (settings.DEBUG or not settings.SITE_URL.startswith("https://")
                    or settings.EMAIL_BACKEND != "django.core.mail.backends.smtp.EmailBackend"
                    or not settings.EMAIL_HOST):
        raise ImproperlyConfigured("Live payments require HTTPS, production settings, and SMTP email.")
    return stripe.StripeClient(key, max_network_retries=2), is_live


@require_POST
def create_checkout(request):
    if len(request.body) > 8192:
        return JsonResponse({"error": "Cart is too large."}, status=400)
    try:
        payload = json.loads(request.body)
        items = resolve_cart(payload)
        attempt = str(uuid.UUID(payload.get("attempt_id", "")))
    except (ValueError, TypeError, AttributeError, UnicodeDecodeError):
        return JsonResponse({"error": "Please check your cart and try again."}, status=400)
    try:
        client, livemode = payment_client()
    except ImproperlyConfigured:
        return JsonResponse({"error": "Online checkout is not available yet. Please try again later."}, status=503)

    # Bind retries to this browser session and exact cart. The same attempt cannot
    # create multiple charges when the network drops after creating a session.
    if not request.session.session_key:
        request.session.create()
    order_id = uuid.uuid5(uuid.NAMESPACE_URL, request.session.session_key + ":" + attempt)
    defaults = {
        "items": items, "amount_total": sum(i["unit_amount"] * i["quantity"] for i in items),
        "currency": settings.STORE_CURRENCY, "livemode": livemode,
    }
    order, _ = Order.objects.get_or_create(id=order_id, defaults=defaults)
    if order.items != items or order.livemode != livemode:
        return JsonResponse({"error": "Your cart changed. Please refresh and try again."}, status=409)
    if order.status != Order.Status.PENDING:
        return JsonResponse({"error": "This checkout has finished. Refresh before starting a new order."}, status=409)

    try:
        if order.stripe_session_id:
            session = client.v1.checkout.sessions.retrieve(order.stripe_session_id)
        else:
            session = client.v1.checkout.sessions.create({
                "mode": "payment",
                "client_reference_id": str(order.id),
                "metadata": {"order_id": str(order.id)},
                "line_items": [{"quantity": item["quantity"], "price_data": {
                    "currency": order.currency, "unit_amount": item["unit_amount"],
                    "product_data": {"name": item["name"]},
                }} for item in items],
                "shipping_address_collection": {"allowed_countries": settings.STORE_SHIPPING_COUNTRIES},
                "success_url": settings.SITE_URL + "/checkout/success/?session_id={CHECKOUT_SESSION_ID}",
                "cancel_url": settings.SITE_URL + "/?checkout=cancelled",
            }, options={"idempotency_key": f"checkout-{order.id}"})
            Order.objects.filter(pk=order.id).update(stripe_session_id=session.id)
        if session.status != "open" or not session.url:
            return JsonResponse({"error": "This checkout has finished. Refresh before trying again."}, status=409)
    except stripe.StripeError:
        logger.warning("Stripe checkout could not be created for order %s", order.id)
        return JsonResponse({"error": "Payment service is temporarily unavailable. Please retry."}, status=502)

    # Only this browser can see order status/details on the return page.
    request.session["checkout_order_id"] = str(order.id)
    return JsonResponse({"url": session.url})


def record_payment(session, event_livemode):
    """Accept only a signed Stripe event that matches our server-created order."""
    order_id = (session.get("metadata") or {}).get("order_id")
    try:
        order_id = uuid.UUID(order_id)
    except (ValueError, TypeError, AttributeError):
        return None  # Checkout created elsewhere in the same Stripe account.
    with transaction.atomic():
        # Acquire a write lock before reading, including on SQLite.
        found = Order.objects.filter(pk=order_id).update(id=order_id)
        if not found:
            return None
        order = Order.objects.get(pk=order_id)
        if (session.get("mode") != "payment" or session.get("payment_status") != "paid"
                or session.get("status") != "complete"):
            return None
        if (session.get("client_reference_id") != str(order.id)
                or session.get("amount_total") != order.amount_total
                or session.get("currency") != order.currency
                or event_livemode != order.livemode
                or session.get("livemode") != order.livemode
                or (order.stripe_session_id and session.get("id") != order.stripe_session_id)):
            raise ValueError("Stripe payment does not match order")
        if order.status != Order.Status.PAID:
            customer = session.get("customer_details") or {}
            shipping = (session.get("collected_information") or {}).get("shipping_details")
            order.status = Order.Status.PAID
            order.paid_at = timezone.now()
            order.stripe_session_id = session["id"]
            order.stripe_payment_intent = session.get("payment_intent") or ""
            order.customer_email = customer.get("email") or ""
            order.customer_name = customer.get("name") or ""
            order.shipping_details = shipping or session.get("shipping_details") or {}
            order.save()
        queue_order_emails(order)
    return order.id


@csrf_exempt  # Stripe authenticates with its signature, not a browser CSRF cookie.
@require_POST
def stripe_webhook(request):
    if not settings.STRIPE_WEBHOOK_SECRET:
        return HttpResponse(status=503)
    if len(request.body) > 262144:
        return HttpResponse(status=400)
    try:
        event = stripe.Webhook.construct_event(
            request.body, request.headers.get("Stripe-Signature", ""), settings.STRIPE_WEBHOOK_SECRET,
        ).to_dict()
    except (ValueError, stripe.SignatureVerificationError):
        return HttpResponse(status=400)
    session = event["data"]["object"]
    event_type = event["type"]
    if event_type in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        try:
            order_id = record_payment(session, event.get("livemode", False))
        except ValueError:
            logger.error("Rejected Stripe payment/order mismatch for event %s", event["id"])
            return HttpResponse(status=400)
        if order_id:
            _, failed = send_pending_notifications(order_id)
            if failed:
                return HttpResponse(status=503)  # Stripe retries; paid order remains saved.
    elif event_type in ("checkout.session.expired", "checkout.session.async_payment_failed"):
        status = Order.Status.EXPIRED if event_type.endswith("expired") else Order.Status.FAILED
        Order.objects.filter(stripe_session_id=session.get("id"), status=Order.Status.PENDING,
                             livemode=event.get("livemode", False)).update(status=status)
    return HttpResponse(status=200)


def browser_order(request):
    order_id = request.session.get("checkout_order_id")
    session_id = request.GET.get("session_id", "")
    if not order_id or not session_id:
        return None
    return Order.objects.filter(pk=order_id, stripe_session_id=session_id).first()


@require_GET
def checkout_success(request):
    order = browser_order(request)
    return render(request, "store/checkout_success.html", {"order": order})


@require_GET
def checkout_status(request):
    order = browser_order(request)
    if not order:
        return JsonResponse({"error": "Order not found."}, status=404)
    return JsonResponse({"status": order.status})
