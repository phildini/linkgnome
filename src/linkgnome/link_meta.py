"""Link metadata fetching and caching."""

from __future__ import annotations

import asyncio
import html

import httpx
from bs4 import BeautifulSoup

from linkgnome.db import LinkgnomeDB


async def fetch_all_titles(
    urls: list[str],
    db: LinkgnomeDB,
    timeout: float = 5.0,
    max_concurrent: int = 8,
) -> dict[str, str | None]:
    """Fetch titles for all URLs in parallel with concurrency control.

    Returns dict mapping original URL -> title (None for broken/failed URLs).
    """
    semaphore = asyncio.Semaphore(max_concurrent)

    async def fetch_one(url: str) -> tuple[str, str | None]:
        async with semaphore:
            cached = db.get_url_metadata(url)
            if cached is not None:
                if cached["status_code"] >= 400:
                    return (url, None)
                return (url, cached["title"])

            try:
                headers = {
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.5",
                }
                async with httpx.AsyncClient(
                    timeout=timeout,
                    follow_redirects=True,
                    max_redirects=5,
                ) as client:
                    response = await client.get(url, headers=headers)
                    final_url = str(response.url)

                    content_type = response.headers.get("content-type", "")
                    if "text/html" not in content_type:
                        db.save_url_metadata(url, url, response.status_code, final_url=final_url)
                        return (final_url, url)

                    html_content = response.text
                    title = _extract_title(html_content)
                    result = title or url
                    db.save_url_metadata(url, result, response.status_code, final_url=final_url)
                    return (final_url, result)

            except Exception:
                db.save_url_metadata(url, None, 0)
                return (url, None)

    tasks = [fetch_one(url) for url in urls]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    metadata: dict[str, str | None] = {}
    for result in results:
        if isinstance(result, Exception):
            continue
        if result is None:
            continue
        url, title = result
        metadata[url] = title

    return metadata


def _is_valid_title(title: str) -> bool:
    """Reject titles that are clearly HTML attribute garbage."""
    if len(title) < 3:
        return False
    if "=" in title:
        return False
    return True


def _extract_title(html_content: str) -> str | None:
    """Extract page title from HTML, trying og:title, twitter:title, then <title>."""
    soup = BeautifulSoup(html_content, "html.parser")

    tag = soup.find("meta", property="og:title")
    if tag and tag.get("content"):
        title = tag["content"].strip()
        if _is_valid_title(title):
            return html.unescape(title) if title else None

    tag = soup.find("meta", attrs={"name": "twitter:title"})
    if tag and tag.get("content"):
        title = tag["content"].strip()
        if _is_valid_title(title):
            return html.unescape(title) if title else None

    if soup.title and soup.title.string:
        title = soup.title.string.strip()
        if _is_valid_title(title):
            return html.unescape(title) if title else None

    return None
