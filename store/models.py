from django.db import models # type: ignore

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