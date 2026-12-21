"""Admin configuration for billing."""
from django.contrib import admin

from billing.models import Price, StripeEvent


@admin.register(Price)
class PriceAdmin(admin.ModelAdmin):
    list_display = ["name", "amount_dollars", "interval", "active", "stripe_price_id"]
    list_filter = ["active", "interval"]


@admin.register(StripeEvent)
class StripeEventAdmin(admin.ModelAdmin):
    list_display = ["event_type", "event_id", "processed_at"]
    search_fields = ["event_id", "event_type"]
    readonly_fields = ["event_id", "event_type", "processed_at"]
