from django.contrib import admin # type: ignore
from .models import Product
from .models import Order, OrderNotification


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "price", "stock", "active")
    list_filter = ("active",)
    search_fields = ("name",)


class NotificationInline(admin.TabularInline):
    model = OrderNotification
    extra = 0
    fields = ("kind", "recipient", "sent_at")
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "created_at", "status", "customer_email", "amount_total", "currency", "livemode")
    list_filter = ("status", "livemode")
    search_fields = ("id", "customer_email", "stripe_session_id")
    readonly_fields = tuple(field.name for field in Order._meta.fields)
    inlines = (NotificationInline,)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
