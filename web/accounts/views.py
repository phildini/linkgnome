"""Authentication and account management views."""
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from accounts.bluesky import verify_credentials
from accounts.forms import (
    BlueskyConnectForm,
    InstanceUrlForm,
)
from accounts.mastodon import (
    build_authorize_url,
    clear_instance_cache,
    exchange_code,
    fetch_identity_fields,
    register_instance_app,
)
from accounts.models import BlueskyAccount, MastodonAccount

logger = logging.getLogger(__name__)


def login_view(request):
    if request.user.is_authenticated:
        return redirect("/")

    return render(request, "accounts/login.html")


@require_http_methods(["POST"])
def login_send_link(request):
    next_url = request.GET.get("next", "")
    try:
        from stagedoor.views import login_post
        return login_post(request)
    except Exception:
        logger.exception("Failed to send login link")
        messages.error(request, "Something went wrong sending the login link. Please try again.")
        login_url = reverse("accounts:login")
        if next_url:
            login_url += f"?next={next_url}"
        return redirect(login_url)


@login_required
def settings_view(request):
    user = request.user
    mastodon_accounts = user.mastodon_accounts.all()
    bluesky_accounts = user.bluesky_accounts.all()

    return render(request, "accounts/settings.html", {
        "mastodon_accounts": mastodon_accounts,
        "bluesky_accounts": bluesky_accounts,
        "user": user,
        "can_add_mastodon": user.mastodon_accounts.filter(is_active=True).count() < user.max_mastodon_accounts,
        "can_add_bluesky": user.bluesky_accounts.filter(is_active=True).count() < user.max_bluesky_accounts,
    })


@login_required
def connect_mastodon(request):
    if not request.user.is_fully_activated:
        return redirect("accounts:settings")

    user = request.user

    if user.mastodon_accounts.filter(is_active=True).count() >= user.max_mastodon_accounts:
        return render(request, "accounts/plan_limit.html", {
            "platform": "Mastodon",
            "plan": "Gnome",
        })

    if request.method == "POST":
        form = InstanceUrlForm(request.POST)
        if form.is_valid():
            instance_url = form.cleaned_data["instance_url"]
            callback_url = request.build_absolute_uri(
                reverse("accounts:mastodon_callback")
            )
            clear_instance_cache(instance_url)
            try:
                app = register_instance_app(instance_url, callback_url)
            except Exception as e:
                logger.exception("Failed to register app with %s", instance_url)
                form.add_error("instance_url", f"Failed to register with this instance: {e}")
                return render(request, "accounts/connect_mastodon.html", {"form": form})

            auth_url = build_authorize_url(
                instance_url, app["client_id"], callback_url
            )
            request.session["mastodon_state"] = {
                "instance_url": instance_url,
                "client_id": app["client_id"],
                "client_secret": app["client_secret"],
            }
            return HttpResponseRedirect(auth_url)
    else:
        form = InstanceUrlForm()

    return render(request, "accounts/connect_mastodon.html", {"form": form})


@login_required
def mastodon_callback(request):
    state = request.session.pop("mastodon_state", None)
    if not state:
        return redirect("accounts:settings")

    code = request.GET.get("code")
    if not code:
        return redirect("accounts:settings")

    callback_url = request.build_absolute_uri(reverse("accounts:mastodon_callback"))
    try:
        token_data = exchange_code(
            state["instance_url"],
            state["client_id"],
            state["client_secret"],
            code,
            callback_url,
        )
    except Exception as e:
        logger.exception("Mastodon OAuth callback failed")
        return render(request, "accounts/connect_failed.html", {
            "platform": "Mastodon",
            "error": str(e),
        })

    access_token = token_data["access_token"]
    mastodon_user_id = str(token_data.get("id") or "")
    mastodon_username = token_data.get("username") or ""
    me_field = token_data.get("me", "")
    if not mastodon_username and me_field:
        mastodon_username = me_field.rstrip("/").split("/")[-1]

    if not mastodon_user_id or not mastodon_username:
        try:
            identity = fetch_identity_fields(state["instance_url"], access_token)
        except Exception as e:
            logger.exception("Failed to fetch Mastodon identity")
            return render(request, "accounts/connect_failed.html", {
                "platform": "Mastodon",
                "error": str(e),
            })
        mastodon_user_id = identity["mastodon_user_id"] or mastodon_user_id
        mastodon_username = identity["mastodon_username"] or mastodon_username

    MastodonAccount.objects.create(
        user=request.user,
        instance_url=state["instance_url"],
        access_token=access_token,
        mastodon_user_id=mastodon_user_id,
        mastodon_username=mastodon_username,
        is_active=True,
    )
    return redirect("feeds:dashboard")


@login_required
def connect_bluesky(request):
    if not request.user.is_fully_activated:
        return redirect("accounts:settings")

    user = request.user

    if user.bluesky_accounts.filter(is_active=True).count() >= user.max_bluesky_accounts:
        return render(request, "accounts/plan_limit.html", {
            "platform": "Bluesky",
            "plan": "Gnome",
        })

    if request.method == "POST":
        form = BlueskyConnectForm(request.POST)
        if form.is_valid():
            handle = form.cleaned_data["handle"]
            app_password = form.cleaned_data["app_password"]
            try:
                session = verify_credentials(handle, app_password)
            except Exception as e:
                logger.exception("Bluesky verification failed")
                form.add_error(None, f"Verification failed: {e}")
                return render(request, "accounts/connect_bluesky.html", {"form": form})

            BlueskyAccount.objects.create(
                user=request.user,
                handle=handle,
                app_password=app_password,
                did=session.get("did", ""),
                is_active=True,
            )
            return redirect("feeds:dashboard")
    else:
        form = BlueskyConnectForm()

    return render(request, "accounts/connect_bluesky.html", {"form": form})


@login_required
def disconnect_mastodon(request, account_id):
    if request.method == "POST":
        account = request.user.mastodon_accounts.filter(id=account_id).first()
        if account:
            account.is_active = False
            account.save()
    return redirect("accounts:settings")


@login_required
def disconnect_bluesky(request, account_id):
    if request.method == "POST":
        account = request.user.bluesky_accounts.filter(id=account_id).first()
        if account:
            account.is_active = False
            account.save()
    return redirect("accounts:settings")
