from django.db import models # type: ignore
import uuid

class Product(models.Model):
    name = models.CharField(max_length=2000)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    image = models.CharField(max_length=500, blank=True)
    description = models.TextField (blank=True)
    stock = models.PositiveBigIntegerField(default=0)
    active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class EmailVerification(models.Model):
    user = models.OneToOneField(
        "auth.User",
        on_delete=models.CASCADE
    )


    code = models.CharField(max_length=6)

    created_at = models.DateTimeField(auto_now_add=True)

    verified = models.BooleanField(default=False)

    def __str__(self):
        return self.user.username


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting payment"
        PAID = "paid", "Paid"
        EXPIRED = "expired", "Checkout expired"
        FAILED = "failed", "Payment failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    # Immutable purchase snapshot: prices are always resolved by the server.
    items = models.JSONField(default=list)
    amount_total = models.PositiveIntegerField(help_text="Total in cents")
    currency = models.CharField(max_length=3, default="usd")
    stripe_session_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    stripe_payment_intent = models.CharField(max_length=255, blank=True)
    customer_email = models.EmailField(blank=True)
    customer_name = models.CharField(max_length=255, blank=True)
    shipping_details = models.JSONField(default=dict, blank=True)
    livemode = models.BooleanField(default=False)

    def __str__(self):
        return str(self.id)


class OrderNotification(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=16)
    recipient = models.EmailField()
    subject = models.CharField(max_length=255)
    body = models.TextField()
    sent_at = models.DateTimeField(null=True, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "kind"], name="unique_order_notification")
        ]
