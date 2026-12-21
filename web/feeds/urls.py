"""Feed URL configuration."""
from django.urls import path

from feeds import views

app_name = "feeds"

urlpatterns = [
    path("", views.landing, name="landing"),
    path("pricing/", views.pricing, name="pricing"),
    path("beta/", views.beta, name="beta"),
    path("terms/", views.terms, name="terms"),
    path("privacy/", views.privacy, name="privacy"),
    path("refunds/", views.refunds, name="refunds"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("feeds/table/", views.feed_table, name="feed_table"),
    path("feeds/refresh/", views.refresh_feeds, name="refresh_feeds"),
    path("feeds/status/", views.feed_status, name="feed_status"),
    path("feeds/refresh-button/", views.refresh_button, name="refresh_button"),
]
