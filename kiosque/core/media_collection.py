"""Discover individual playback pages from public TV catalogues."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .client import async_get_with_retry
from .media import EpisodeName, FlatPlaylist, MediaError, MediaService

_ARTE_HOSTS = {"arte.tv", "www.arte.tv"}
_ARTE_VIDEOS = r"/(?:fr|de|en|es|it|pl)/videos/"
_ARTE_SERIES = re.compile(_ARTE_VIDEOS + r"RC-\d{6}(?:/[^/]+)?/?")
_ARTE_EPISODE = re.compile(_ARTE_VIDEOS + r"\d{6}-\d{3}-[AF](?:/[^/]+)?/?")
_MAX_ARTE_EPISODES = 1000
_EPISODE_LABEL = re.compile(r"(?P<group>.+?)\s*\((?P<number>[1-9]\d*)/\d+\)$")
_SEASON_LABEL = re.compile(
    r"\b(?:saison|season|staffel|stagione|temporada|sezon)\s+([1-9]\d*)\b",
    re.IGNORECASE,
)

_HOSTS = {"france.tv", "www.france.tv"}
_COLLECTION = re.compile(r"/collection/[^/]+/?")
_VIDEO = re.compile(r"/(?:[^/]+/)+\d+-[^/]+\.html")


@dataclass(frozen=True)
class CollectionVideo:
    title: str
    url: str
    episode: EpisodeName | None = None


def is_france_tv_collection(url: str) -> bool:
    parsed = urlsplit(url)
    return (
        parsed.scheme in {"http", "https"}
        and parsed.hostname in _HOSTS
        and bool(_COLLECTION.fullmatch(parsed.path))
    )


def is_arte_series(url: str) -> bool:
    parsed = urlsplit(url)
    return (
        parsed.scheme in {"http", "https"}
        and parsed.hostname in _ARTE_HOSTS
        and bool(_ARTE_SERIES.fullmatch(parsed.path))
    )


def is_media_collection(url: str) -> bool:
    return is_france_tv_collection(url) or is_arte_series(url)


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


def _season_numbers(groups: dict[str, None]) -> dict[str, int]:
    explicit = {
        group: int(match[1])
        for group in groups
        if (match := _SEASON_LABEL.search(group))
    }
    reserved = set(explicit.values())
    next_season = 1
    seasons = {}
    for group in groups:
        if group in explicit:
            seasons[group] = explicit[group]
        else:
            # Some seasons only have a subtitle, e.g. Twin Peaks: The Return.
            while next_season in reserved:
                next_season += 1
            seasons[group] = next_season
            next_season += 1
    return seasons


def parse_arte_episodes(playlist: FlatPlaylist) -> list[CollectionVideo]:
    videos: dict[str, CollectionVideo] = {}
    numbered: dict[str, tuple[str, int, str]] = {}
    groups: dict[str, None] = {}
    series = playlist.title.strip()
    root = re.compile(
        rf"^{re.escape(series)}(?=$|[\s:\-\u2013\u2014])", re.IGNORECASE
    )
    for entry in playlist.entries:
        url = entry.get("url")
        if not isinstance(url, str):
            continue
        parsed = urlsplit(url)
        episode = _ARTE_EPISODE.fullmatch(parsed.path)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.hostname not in _ARTE_HOSTS
            or not episode
        ):
            continue
        # Aliases with a different slug or tracking query are the same episode.
        episode_id = parsed.path.split("/")[3]
        if episode_id in videos:
            continue
        title = str(entry.get("title") or f"Episode {len(videos) + 1}").strip()
        videos[episode_id] = CollectionVideo(
            title, "https://www.arte.tv" + parsed.path
        )
        match = _EPISODE_LABEL.fullmatch(title)
        if series and match and root.match(match["group"]):
            group = match["group"].strip()
            groups[group] = None
            subtitle = str(entry.get("alt_title") or "").strip()
            if subtitle in {title, group, series}:
                subtitle = ""
            numbered[episode_id] = (group, int(match["number"]), subtitle)

    seasons = _season_numbers(groups)
    multi_season = any(number > 1 for number in seasons.values())
    for episode_id, (group, number, subtitle) in numbered.items():
        video = videos[episode_id]
        videos[episode_id] = CollectionVideo(
            title=video.title,
            url=video.url,
            episode=EpisodeName(
                series=series,
                season=seasons[group] if multi_season else None,
                number=number,
                title=subtitle,
            ),
        )
    return list(videos.values())


async def discover_collection(
    url: str, service: MediaService
) -> list[CollectionVideo]:
    if is_france_tv_collection(url):
        response = await async_get_with_retry(url, timeout=15.0)
        response.raise_for_status()
        videos = parse_collection(response.content, str(response.url))
    elif is_arte_series(url):
        playlist = await service.list_playlist(url, limit=_MAX_ARTE_EPISODES)
        videos = parse_arte_episodes(playlist)
    else:
        raise MediaError("Unsupported media collection.")
    if not videos:
        raise MediaError("No individual videos found in this collection.")
    return videos
