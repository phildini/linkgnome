"""Root URL configuration for linkgnome-web."""
from accounts import oidc
from billing.webhook import stripe_webhook
from django.contrib import admin
from django.db import connection
from django.http import HttpResponse
from django.urls import include, path


def health_check(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        return HttpResponse("database unavailable", status=503)
    return HttpResponse("ok")


urlpatterns = [
    path("health/", health_check),
    path("login/oidc", oidc.oidc_begin),
    path("login/oidc/", oidc.oidc_begin),
    path("", include("social_django.urls", namespace="social")),
    path("admin/login/", oidc.admin_login, name="admin_oidc_login"),
    path("admin/", admin.site.urls),
    path("auth/", include("stagedoor.urls", namespace="stagedoor")),
    path("accounts/", include("accounts.urls")),
    path("billing/", include("billing.urls")),
    path("stripe/webhook/", stripe_webhook),
    path("", include("feeds.urls")),
]
