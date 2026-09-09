from django.contrib import admin # type: ignore
from .models import Product


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "price", "stock", "active")
    list_filter = ("active",)
    search_fields = ("name",)
