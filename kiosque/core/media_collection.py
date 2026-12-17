"""Discover individual playback pages from a public France TV collection."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .client import async_get_with_retry
from .media import MediaError

_HOSTS = {"france.tv", "www.france.tv"}
_COLLECTION = re.compile(r"/collection/[^/]+/?")
_VIDEO = re.compile(r"/(?:[^/]+/)+\d+-[^/]+\.html")


@dataclass(frozen=True)
class CollectionVideo:
    title: str
    url: str


def is_france_tv_collection(url: str) -> bool:
    parsed = urlsplit(url)
    return (
        parsed.scheme in {"http", "https"}
        and parsed.hostname in _HOSTS
        and bool(_COLLECTION.fullmatch(parsed.path))
    )


def parse_collection(html: bytes, url: str) -> list[CollectionVideo]:
    page = BeautifulSoup(html, "lxml")
    videos: dict[str, CollectionVideo] = {}
    for link in page.select("main a[data-card-link][href]"):
        parsed = urlsplit(urljoin(url, str(link["href"])))
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.hostname not in _HOSTS
            or not _VIDEO.fullmatch(parsed.path)
        ):
            continue
        target = "https://www.france.tv" + parsed.path
        label = link.find("span")
        title = link.get("aria-label") or (
            label.get_text(" ", strip=True)
            if label
            else link.get_text(" ", strip=True)
        )
        if not title:
            title = parsed.path.rsplit("/", 1)[-1].removesuffix(".html")
        videos.setdefault(target, CollectionVideo(str(title), target))
    return list(videos.values())


async def discover_collection(url: str) -> list[CollectionVideo]:
    if not is_france_tv_collection(url):
        raise MediaError("Unsupported media collection.")
    response = await async_get_with_retry(url, timeout=15.0)
    response.raise_for_status()
    videos = parse_collection(response.content, str(response.url))
    if not videos:
        raise MediaError("No individual videos found in this collection.")
    return videos
