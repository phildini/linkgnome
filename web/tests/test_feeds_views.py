"""Tests for feeds views (dashboard, refresh, polling)."""
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from feeds.models import ScoredLink, FeedFetchJob


class LandingTest(TestCase):
    def test_landing_shows_homepage_for_anonymous_users(self):
        response = self.client.get(reverse("feeds:landing"))
        assert response.status_code == 200

    def test_landing_redirects_authenticated_users_to_dashboard(self):
        user = User.objects.create_user(username="landing_user", email="l@b.com", password="x")
        self.client.force_login(user)
        response = self.client.get(reverse("feeds:landing"))
        assert response.status_code == 302
        assert response.url == reverse("feeds:dashboard")


class DashboardTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="dash_user", email="d@b.com", password="x",
        )
        self.user.email_verified = True
        self.user.save()

    def test_dashboard_requires_login(self):
        response = self.client.get(reverse("feeds:dashboard"))
        assert response.status_code == 302

    def test_dashboard_shows_empty_state(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("feeds:dashboard"))
        assert response.status_code == 200
        assert b"No links yet" in response.content

    def test_dashboard_shows_links(self):
        self.client.force_login(self.user)
        from django.utils import timezone
        ScoredLink.objects.create(
            user=self.user, url="https://example.com/a", score=10.0,
            platform="mastodon", title="Test Link",
            last_seen_at=timezone.now(),
        )
        response = self.client.get(reverse("feeds:dashboard"))
        assert response.status_code == 200
        assert b"Test Link" in response.content
        assert b"10" in response.content

    def test_dashboard_shows_refresh_button(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("feeds:dashboard"))
        assert b"Refresh" in response.content

    def test_dashboard_header_shows_last_and_next_refresh(self):
        from feeds.models import FeedFetchJob
        self.client.force_login(self.user)
        last_refresh = timezone.now() - timezone.timedelta(minutes=10)
        self.user.last_refresh_at = last_refresh
        self.user.save()
        FeedFetchJob.objects.create(user=self.user, status="completed")

        response = self.client.get(reverse("feeds:dashboard"))
        content = response.content.decode()
        assert "Last refresh:" in content
        assert "Next predicted refresh:" in content
        assert last_refresh.date().isoformat() in content or last_refresh.astimezone().date().isoformat() in content
        assert "Never" not in content
        assert response.context["last_refresh_at"] is not None
        next_refresh = response.context["next_refresh_at"]
        assert next_refresh > timezone.now()

    def test_dashboard_header_shows_never_when_no_refresh(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("feeds:dashboard"))
        assert b"Last refresh: Never" in response.content

    def test_dashboard_tooltip_shows_time_posted_and_time_decay(self):
        self.client.force_login(self.user)
        posted_at = timezone.now() - timezone.timedelta(hours=6)
        ScoredLink.objects.create(
            user=self.user, url="https://example.com/a", score=10.0,
            platform="mastodon", title="Test Link",
            post_count=2, boost_count=1, like_count=2,
            last_seen_at=posted_at,
        )
        response = self.client.get(reverse("feeds:dashboard"))
        content = response.content.decode()
        assert "Time posted:" in content
        assert "Time decay:" in content
        assert "Time decay: ×0.8" in content

    def test_dashboard_shows_connect_prompt(self):
        user = User.objects.create_user(username="newb", email="n@b.com", password="x")
        user.email_verified = True
        user.save()
        self.client.force_login(user)
        response = self.client.get(reverse("feeds:dashboard"))
        assert b"Connect Mastodon" in response.content

    def test_dashboard_pagination(self):
        self.client.force_login(self.user)
        for i in range(30):
            ScoredLink.objects.create(
                user=self.user, url=f"https://example.com/{i}",
                score=float(i), platform="mastodon",
            )
        response = self.client.get(reverse("feeds:dashboard"))
        assert response.status_code == 200
        response_page2 = self.client.get(reverse("feeds:feed_table") + "?page=2")
        assert response_page2.status_code == 200


class RefreshTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="refresh_user", email="r@b.com", password="x",
        )
        self.user.email_verified = True
        self.user.save()

    def test_refresh_requires_login(self):
        response = self.client.post(reverse("feeds:refresh_feeds"))
        assert response.status_code == 302

    def test_refresh_requires_post(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("feeds:refresh_feeds"))
        assert response.status_code == 405

    def test_refresh_shows_cooldown(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("feeds:refresh_feeds"))
        assert response.status_code == 200
        assert b"Refresh" in response.content

    def test_refresh_cooldown_blocks(self):
        self.client.force_login(self.user)
        self.user.last_refresh_at = timezone.now()
        self.user.save()
        response = self.client.post(reverse("feeds:refresh_feeds"))
        assert response.status_code == 200
        assert b"300" in response.content or b"299" in response.content


class FeedTableTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="table_user", email="t@b.com", password="x",
        )

    def test_empty_table(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("feeds:feed_table"))
        assert response.status_code == 200
        assert b"No links yet" in response.content

    def test_table_with_links(self):
        self.client.force_login(self.user)
        from django.utils import timezone
        ScoredLink.objects.create(
            user=self.user, url="https://ex.com", score=5.0, platform="m",
            last_seen_at=timezone.now(),
        )
        response = self.client.get(reverse("feeds:feed_table"))
        assert response.status_code == 200
        assert b"ex.com" in response.content

    def test_table_uses_post_text_as_original_post_link_label(self):
        from bs4 import BeautifulSoup
        from django.template.defaultfilters import truncatechars
        from django.utils import timezone
        self.client.force_login(self.user)
        post_text = "A" * 100
        ScoredLink.objects.create(
            user=self.user, url="https://ex.com/article", score=5.0,
            platform="mastodon", post_text=post_text,
            author_post_urls=["https://mastodon.social/@user/1"],
            last_seen_at=timezone.now(),
        )
        response = self.client.get(reverse("feeds:feed_table"))
        assert response.status_code == 200
        soup = BeautifulSoup(response.content, "html.parser")
        link = soup.find("a", href="https://mastodon.social/@user/1")
        assert link is not None
        assert link.get_text(strip=True) == truncatechars(post_text, 80)
        assert link["title"] == post_text
        assert link["aria-label"] == f"View original post: {post_text}"

    def test_table_falls_back_when_post_text_missing(self):
        from django.utils import timezone
        self.client.force_login(self.user)
        ScoredLink.objects.create(
            user=self.user, url="https://ex.com/article", score=5.0,
            platform="mastodon",
            author_post_urls=["https://mastodon.social/@user/1"],
            last_seen_at=timezone.now(),
        )
        response = self.client.get(reverse("feeds:feed_table"))
        assert response.status_code == 200
        assert b"View original post" in response.content
        assert b"ago" not in response.content


class BetaPageTest(TestCase):
    def test_beta_page_loads(self):
        response = self.client.get(reverse("feeds:beta"))
        assert response.status_code == 200

    def test_beta_page_contains_copy(self):
        response = self.client.get(reverse("feeds:beta"))
        assert b"LinkGnome Beta" in response.content
        assert b"public trending feed" in response.content
        assert b"opaque ranking" in response.content
        assert b"ranking algorithm is open source" in response.content

    def test_beta_page_shows_cta_when_unauthenticated(self):
        response = self.client.get(reverse("feeds:beta"))
        assert b"Get Started Free" in response.content

    def test_beta_page_hides_cta_when_authenticated(self):
        user = User.objects.create_user(username="beta_user", email="b@b.com", password="x")
        self.client.force_login(user)
        response = self.client.get(reverse("feeds:beta"))
        assert b"Get Started Free" not in response.content
