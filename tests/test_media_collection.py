import asyncio
from unittest.mock import MagicMock

from kiosque.core.config import MediaConfig
from kiosque.core.media import FlatPlaylist, MediaService
from kiosque.core.media_collection import (
    CollectionVideo,
    discover_collection,
    is_arte_series,
    is_france_tv_collection,
    parse_arte_episodes,
    parse_collection,
)

URL = "https://www.france.tv/collection/japanimation/"


def test_france_tv_collection_routes_separately_from_individual_media():
    assert is_france_tv_collection(URL)
    assert not is_france_tv_collection("https://example.test/collection/fake/")
    assert not is_france_tv_collection("https://www.france.tv/films/123-a.html")
    assert not is_france_tv_collection("https://francetvpro.fr/collection/a/")


def test_collection_extracts_distinct_playback_cards_in_page_order():
    html = b"""
      <nav><a data-card-link href="/nav/999-unrelated.html">Nav</a></nav>
      <main>
        <a data-card-link href="/films/123-first.html?cid=1">
          <span>First title</span><img alt="france.tv">
        </a>
        <a data-card-link href="/films/456-second.html"
           aria-label="Second title"></a>
        <a data-card-link href="https://france.tv/films/123-first.html">Duplicate</a>
        <a data-card-link href="https://example.test/films/890-other.html">Other</a>
        <a data-card-link href="/collection/another/">Other collection</a>
        <a href="/films/909-not-a-card.html">Unrelated link</a>
      </main>
    """
    assert parse_collection(html, URL) == [
        CollectionVideo(
            "First title", "https://www.france.tv/films/123-first.html"
        ),
        CollectionVideo(
            "Second title", "https://www.france.tv/films/456-second.html"
        ),
    ]


def test_arte_lists_seasons_without_resolving_or_downloading_episodes(
    monkeypatch, tmp_path
):
    base = "https://www.arte.tv/fr/videos/"
    url = base + "RC-027513/twin-peaks/"
    assert is_arte_series(url)
    assert not is_arte_series(base + "044639-001-A/twin-peaks/")
    assert not is_arte_series(base + "series-et-fictions/")
    seasons = [
        ("044639", "Twin Peaks - Saison 1", 8, 0),
        ("044639", "Twin Peaks - Saison 2", 22, 8),
        ("126177", "Twin Peaks : The Return", 18, 0),
    ]
    entries = [
        {
            "title": f"{season} ({number}/{count})",
            "url": f"{base}{season_id}-{offset + number:03d}-A/episode/",
        }
        for season_id, season, count, offset in seasons
        for number in range(1, count + 1)
    ]
    entries[0]["alt_title"] = "Pilote"
    downloader = MagicMock()
    download = downloader.return_value.__enter__.return_value
    download.extract_info.return_value = {
        "_type": "playlist",
        "title": "Twin Peaks",
        "entries": [
            *entries,
            {
                "url": entries[-1]["url"] + "?utm_source=duplicate",
                "title": "Duplicate",
            },
            {"url": url, "title": "Not an episode"},
        ],
    }
    monkeypatch.setattr("kiosque.core.media.YoutubeDL", downloader)
    service = MediaService(MediaConfig(), cache_dir=tmp_path / "media")
    episodes = asyncio.run(discover_collection(url, service))
    assert [episode.url for episode in episodes] == [e["url"] for e in entries]
    names = [e.episode.filename_title if e.episode else "" for e in episodes]
    assert len(names) == 48
    assert names[0] == "Twin Peaks S01E01 Pilote"
    assert names[8] == "Twin Peaks S02E01"
    assert names[30] == "Twin Peaks S03E01"
    assert names[-1] == "Twin Peaks S03E18"
    options = downloader.call_args.args[0]
    assert options["extract_flat"] == "in_playlist"
    assert options["playlistend"] > len(entries)
    download.extract_info.assert_called_once_with(url, download=False)


def test_arte_miniseries_uses_episode_number_without_season():
    videos = parse_arte_episodes(
        FlatPlaylist(
            "Eldorado",
            [
                {
                    "url": "https://www.arte.tv/fr/videos/120933-006-A/eldorado-6-6/",
                    "title": "Eldorado (6/6)",
                }
            ],
        )
    )
    episode = videos[0].episode
    assert episode is not None
    assert episode.filename_title == "Eldorado E06"
