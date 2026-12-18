"""Durable email outbox; safe to retry after webhook redelivery or SMTP failure."""
from datetime import timedelta
import logging

from django.conf import settings
from django.core.mail import EmailMessage
from django.db.models import Q
from django.utils import timezone

from .models import OrderNotification

logger = logging.getLogger(__name__)


def queue_order_emails(order):
    lines = [f"Order: {order.id}", "Payment: confirmed", ""]
    for item in order.items:
        total = item["unit_amount"] * item["quantity"] / 100
        lines.append(f'{item["quantity"]} x {item["name"]}: ${total:.2f} {order.currency.upper()}')
    lines += ["", f"Total paid: ${order.amount_total / 100:.2f} {order.currency.upper()}",
              f"Customer: {order.customer_name}", f"Email: {order.customer_email}"]
    shipping = order.shipping_details
    address = shipping.get("address") or {}
    lines += ["", "Delivery address:", shipping.get("name", "")]
    lines += [address.get(key) or "" for key in ("line1", "line2", "city", "state", "postal_code", "country")]
    prefix = "" if order.livemode else "[TEST] "
    body = "\n".join(lines)
    OrderNotification.objects.get_or_create(
        order=order, kind="merchant", defaults={
            "recipient": settings.STORE_ORDER_EMAIL,
            "subject": f"{prefix}CA Natural - Paid order {order.id}",
            "body": body + "\n\nReady for manual fulfillment. No shipping label has been purchased.\n",
        },
    )
    if settings.STORE_CUSTOMER_EMAILS and order.customer_email:
        OrderNotification.objects.get_or_create(
            order=order, kind="customer", defaults={
                "recipient": order.customer_email,
                "subject": f"{prefix}CA Natural - Your order confirmation",
                "body": "Thank you for your order! Your payment is confirmed.\n\n" + body
                        + "\n\nThis confirms your order, not shipment.\n",
            },
        )


def send_pending_notifications(order_id=None):
    pending = OrderNotification.objects.filter(sent_at__isnull=True)
    if order_id is not None:
        pending = pending.filter(order_id=order_id)
    delivered, failed = 0, 0
    for notification in pending.iterator():
        claim = timezone.now()
        # An atomic claim also works on SQLite, where select_for_update is a no-op.
        claimed = OrderNotification.objects.filter(pk=notification.pk, sent_at__isnull=True).filter(
            Q(claimed_at__isnull=True) | Q(claimed_at__lt=claim - timedelta(minutes=5))
        ).update(claimed_at=claim)
        if not claimed:
            continue
        try:
            if not notification.recipient:
                raise ValueError("Missing order email recipient")
            message = EmailMessage(
                notification.subject, notification.body, settings.DEFAULT_FROM_EMAIL,
                [notification.recipient],
                headers={"Message-ID": f"<order-{notification.order_id}-{notification.kind}@ca-natural.local>"},
            )
            if message.send(fail_silently=False) != 1:
                raise RuntimeError("Email backend did not accept the message")
        except Exception:
            # Don't log SMTP exception text: some providers include credentials or PII.
            logger.warning("Order email delivery failed for notification %s; queued for retry", notification.pk)
            OrderNotification.objects.filter(pk=notification.pk, claimed_at=claim).update(claimed_at=None)
            failed += 1
        else:
            OrderNotification.objects.filter(pk=notification.pk, claimed_at=claim).update(sent_at=timezone.now(), claimed_at=None)
            delivered += 1
    return delivered, failed
