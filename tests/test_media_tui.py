"""Headless Textual tests for media previews and app-owned downloads."""

import asyncio
import threading
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from PIL import Image
from textual.containers import VerticalScroll
from textual.widgets import (
    Button,
    Footer,
    Markdown,
    MarkdownViewer,
    ProgressBar,
    Select,
    SelectionList,
    Static,
)

from kiosque.api.raindrop import RaindropAPI, RaindropItem
from kiosque.core.config import MediaConfig
from kiosque.core.media import (
    DownloadCancelled,
    DownloadProgress,
    DownloadSelection,
    EpisodeName,
    MediaFormat,
    MediaInfo,
    MediaService,
    SubtitleTrack,
)
from kiosque.core.media_collection import CollectionVideo
from kiosque.tui.media import DownloadsScreen, MediaDownload, MediaModalScreen
from kiosque.tui.preview import LinkActions, RemotePhoto
from kiosque.tui.raindrop import Entry
from kiosque.tui.tui import Kiosque, MarkdownModalScreen

URL = "https://www.youtube.com/watch?v=YE7VzlLtp-4"


class MediaTestApp(Kiosque):
    CSS_PATH = Path(__file__).parents[1] / "kiosque/tui/kiosque.tcss"

    def on_load(self, event) -> None:
        self.has_raindrop = True

    async def on_mount(self) -> None:
        pass


@pytest.fixture
def service(tmp_path):
    service = MediaService(
        MediaConfig(download_dir=tmp_path / "downloads"),
        cache_dir=tmp_path / "cache",
    )
    info = MediaInfo(
        id="example",
        title="Example [original]",
        formats=[
            MediaFormat(id="a", ext="m4a", acodec="aac"),
            MediaFormat(id="v", ext="mp4", vcodec="h264", acodec="aac"),
        ],
        subtitles=[SubtitleTrack(language="en", ext="vtt")],
    )
    service._store(URL, info)
    return service


def make_app(service):
    app = MediaTestApp()
    app._media_service = service
    return app


def footer_key(screen, key):
    footer = screen.query_one("#media-footer", Footer)
    return next(
        widget
        for widget in footer.query("FooterKey")
        if getattr(widget, "key", None) == key
    )


def raindrop_item(url=URL, *, item_id=1, title="Example"):
    return RaindropItem.model_validate(
        {
            "_id": item_id,
            "title": title,
            "excerpt": "Description",
            "link": url,
            "created": "2026-01-01T00:00:00Z",
            "lastUpdate": "2026-01-01T00:00:00Z",
            "collection": {"_id": 0},
            "type": "video",
            "user": {},
        }
    )


def bookmark(url=URL):
    return Entry(raindrop_item(url))


def test_raindrop_pages_are_visible_before_the_refresh_finishes(
    service, monkeypatch
):
    monkeypatch.setattr(
        "kiosque.tui.tui.validate_raindrop_config", lambda: None
    )
    monkeypatch.setattr("kiosque.tui.tui.validate_github_config", lambda: None)
    app = make_app(service)

    async def run():
        second_page = asyncio.Event()
        first_page_visible = asyncio.Event()
        duplicate = raindrop_item(item_id=2, title="Newest")

        async def pages():
            yield [duplicate, raindrop_item(item_id=3, title="Also new")]
            first_page_visible.set()
            await second_page.wait()
            yield [duplicate, raindrop_item(item_id=4, title="Older new")]

        async with app.run_test(size=(120, 45)):
            app.raindrop_client = MagicMock(iter_item_pages_async=pages)
            container = app.query_one("#raindrop-entries", VerticalScroll)
            await container.mount(bookmark())
            refresh = asyncio.create_task(app._refresh_raindrop())
            try:
                await asyncio.wait_for(first_page_visible.wait(), 2)
                assert not refresh.done()
                assert [entry.item_id for entry in container.query(Entry)] == [
                    2,
                    3,
                    1,
                ]
                second_page.set()
                await asyncio.wait_for(refresh, 2)
                assert [entry.item_id for entry in container.query(Entry)] == [
                    2,
                    3,
                    4,
                    1,
                ]
            finally:
                second_page.set()
                await refresh

    asyncio.run(run())


@pytest.mark.parametrize("size", [(80, 24), (140, 80)])
def test_media_panel_matches_markdown_preview(service, size):
    app = make_app(service)

    async def run():
        async with app.run_test(size=size) as pilot:
            app.push_screen(MarkdownModalScreen("# Article preview"))
            await pilot.pause()
            viewer = app.screen.query_one(MarkdownViewer)
            expected_region = viewer.region
            expected_styles = {
                key: getattr(viewer.styles, key)
                for key in (
                    "padding",
                    "border",
                    "background",
                    "max_width",
                    "max_height",
                )
            }
            await pilot.press("space")
            app.preview_media(URL)
            await pilot.pause()
            panel = app.screen.query_one("#media-panel")
            assert panel.region == expected_region
            for key, expected in expected_styles.items():
                assert getattr(panel.styles, key) == expected

    asyncio.run(run())


def test_media_footer_actions_and_click_to_close(service):
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            app.preview_media(URL)
            await pilot.pause()
            footer = app.screen.query_one("#media-footer", Footer)
            actions = {
                getattr(widget, "key", None): getattr(
                    widget, "description", None
                )
                for widget in footer.query("FooterKey")
            }
            assert actions == {
                "ctrl+s": "Download",
                "r": "Refresh",
                "x": "Cancel job",
                "space": "Close",
            }
            assert not app.screen.query(Button)
            await pilot.click(footer_key(app.screen, "space"))
            assert not isinstance(app.screen, MediaModalScreen)

    asyncio.run(run())


def test_download_footer_disabled_until_metadata_is_ready(service, monkeypatch):
    info = service.cached(URL)
    release = asyncio.Event()

    async def discover(*args, **kwargs):
        await release.wait()
        return info

    monkeypatch.setattr(service, "cached", lambda _: None)
    monkeypatch.setattr(service, "discover", discover)
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            app.preview_media(URL)
            await pilot.pause()
            assert footer_key(app.screen, "ctrl+s").has_class("-disabled")
            await pilot.press("ctrl+s")
            await pilot.click(footer_key(app.screen, "ctrl+s"))
            assert not app._media_downloads
            release.set()
            await pilot.pause()
            assert not footer_key(app.screen, "ctrl+s").has_class("-disabled")

    asyncio.run(run())


def test_cached_picker_selection_and_subtitle_enter(service, monkeypatch):
    discover = AsyncMock()
    monkeypatch.setattr(service, "discover", discover)
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            app.preview_media(URL)
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, MediaModalScreen)
            assert screen.info is not None
            assert screen.query_one("#media-video", Select).value == "f:v"
            assert "Cached" in str(
                screen.query_one("#media-cache", Static).render()
            )
            subtitles = screen.query_one("#media-subtitles", SelectionList)
            subtitles.focus()
            await pilot.press("enter")
            assert subtitles.selected == ["manual:en:vtt"]
            assert isinstance(app.screen, MediaModalScreen)
            await pilot.press("space")
            assert not isinstance(app.screen, MediaModalScreen)

    asyncio.run(run())
    discover.assert_not_called()


@pytest.mark.parametrize(
    "control",
    [
        "#media-video",
        "#media-audio",
        "#media-subtitles",
        "#media-form",
    ],
)
def test_space_closes_from_any_control(service, control):
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            app.preview_media(URL)
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, MediaModalScreen)
            screen.query_one(control).focus()
            await pilot.press("space")
            assert not isinstance(app.screen, MediaModalScreen)
            assert not app._media_downloads

    asyncio.run(run())


def test_space_closes_expanded_format_selector(service):
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            app.preview_media(URL)
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, MediaModalScreen)
            video = screen.query_one("#media-video", Select)
            video.focus()
            await pilot.press("enter")
            assert video.expanded
            await pilot.press("space")
            assert not isinstance(app.screen, MediaModalScreen)

    asyncio.run(run())


def test_stale_cache_immediate_display_refresh_preserves_choices(
    service, monkeypatch
):
    info = service.cached(URL)
    assert info is not None
    info.fetched_at = time.time() - 30000
    started = asyncio.Event()
    release = asyncio.Event()

    async def discover(*args, **kwargs):
        started.set()
        await release.wait()
        return info.model_copy(update={"title": "Refreshed"})

    monkeypatch.setattr(service, "discover", discover)
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            app.preview_media(URL)
            await started.wait()
            screen = app.screen
            assert isinstance(screen, MediaModalScreen)
            assert screen.info is not None
            screen.query_one("#media-video", Select).value = "none"
            screen.query_one("#media-audio", Select).value = "f:a"
            release.set()
            await pilot.pause()
            assert screen.info.title == "Refreshed"
            assert screen.query_one("#media-video", Select).value == "none"
            assert screen.query_one("#media-audio", Select).value == "f:a"

    asyncio.run(run())


def test_refresh_failure_keeps_cached_choices(service, monkeypatch):
    monkeypatch.setattr(
        service, "discover", AsyncMock(side_effect=ValueError("geo blocked"))
    )
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            app.preview_media(URL)
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, MediaModalScreen)
            await pilot.press("r")
            await pilot.pause()
            assert "geo blocked" in str(
                screen.query_one("#media-cache", Static).render()
            )
            assert screen.info is not None
            assert screen.check_action("download", ()) is True

    asyncio.run(run())


def test_download_survives_close_and_can_be_cancelled_on_reopen(
    service, monkeypatch
):
    started = threading.Event()

    def download(url, selection, cancel, progress):
        started.set()
        progress(DownloadProgress("Downloading 10%", 10))
        assert cancel.wait(5)
        raise DownloadCancelled()

    monkeypatch.setattr(service, "download", download)
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            app.preview_media(URL)
            await pilot.pause()
            assert not app.screen.query(Button)
            assert not footer_key(app.screen, "ctrl+s").has_class("-disabled")
            assert footer_key(app.screen, "x").has_class("-disabled")
            await pilot.click(footer_key(app.screen, "ctrl+s"))
            assert await asyncio.to_thread(started.wait, 2)
            job = app._media_downloads[0]
            await pilot.press("space")
            assert not job.cancel.is_set()
            assert not job.done
            app.preview_media(URL)
            await pilot.pause()
            assert footer_key(app.screen, "ctrl+s").has_class("-disabled")
            assert not footer_key(app.screen, "x").has_class("-disabled")
            await pilot.click(footer_key(app.screen, "x"))
            await pilot.pause()
            assert job.cancel.is_set()
            assert job.done
            assert job.status == "Download cancelled"
            await pilot.pause(0.3)
            assert not footer_key(app.screen, "ctrl+s").has_class("-disabled")
            assert footer_key(app.screen, "x").has_class("-disabled")

    asyncio.run(run())


def test_selection_error_is_not_hidden_by_completed_job(service):
    app = make_app(service)
    app._media_downloads.append(
        MediaDownload(
            URL, DownloadSelection(video="v"), status="Saved", done=True
        )
    )

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            app.preview_media(URL)
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, MediaModalScreen)
            screen.query_one("#media-video", Select).value = "none"
            screen.query_one("#media-audio", Select).value = "none"
            screen.action_download()
            await pilot.pause(0.3)
            assert "Select video, audio or subtitles" in str(
                screen.query_one("#media-progress", Static).render()
            )
            assert len(app._media_downloads) == 1

    asyncio.run(run())


def test_job_history_keeps_active_jobs_in_order(service, monkeypatch):
    monkeypatch.setattr(
        service, "download", lambda *args: service.config.download_dir
    )
    app = make_app(service)
    selection = DownloadSelection(video="v")
    old = MediaDownload(URL, selection, done=True)
    app._media_downloads.append(old)

    async def run():
        async with app.run_test(size=(120, 45)):
            current = app.start_media_download(URL, selection)
            app.start_media_download("https://example.org/other", selection)
            assert app.start_media_download(URL, selection) is current
            assert app._media_downloads.index(old) < app._media_downloads.index(
                current
            )
            await app.workers.wait_for_complete()
            assert current.done
            assert current.status.startswith("Saved to ")

    asyncio.run(run())


@pytest.mark.parametrize(
    "collection",
    [
        "https://www.france.tv/collection/japanimation/",
        "https://www.arte.tv/fr/videos/RC-027513/twin-peaks/",
    ],
)
def test_collection_switches_titles_and_downloads_two_in_parallel(
    service, monkeypatch, collection
):
    first = "https://www.france.tv/films/films-d-animation/123-first.html"
    second = "https://www.france.tv/films/films-d-animation/456-second.html"
    episodes = [
        EpisodeName(series="Twin Peaks", season=number, number=1)
        if "arte.tv" in collection
        else None
        for number in (1, 2)
    ]
    discover = AsyncMock(
        return_value=[
            CollectionVideo("First", first, episodes[0]),
            CollectionVideo("Second", second, episodes[1]),
        ]
    )
    monkeypatch.setattr("kiosque.tui.media.discover_collection", discover)
    original = service.cached(URL)
    assert original is not None
    service._store(
        first, original.model_copy(update={"title": "First", "id": "first"})
    )
    service._store(
        second, original.model_copy(update={"title": "Second", "id": "second"})
    )
    started = {first: threading.Event(), second: threading.Event()}
    finish = threading.Event()

    def download(url, selection, cancel, progress):
        progress(DownloadProgress("Downloading 25%", 25))
        started[url].set()
        assert finish.wait(8)
        assert not cancel.is_set()
        return service.config.download_dir

    monkeypatch.setattr(service, "download", download)
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            entry = bookmark(collection)
            await app.query_one(VerticalScroll).mount(entry)
            entry.focus()
            await pilot.press("space")
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, MediaModalScreen)
            assert screen.info is not None and screen.info.title == "First"
            try:
                await pilot.press("ctrl+s")
                assert await asyncio.to_thread(started[first].wait, 2)
                screen.query_one("#media-collection", Select).value = second
                await pilot.pause()
                assert screen.info is not None and screen.info.title == "Second"
                destination = screen.query_one("#media-destination", Static)
                assert str(service.download_destination(episodes[1])) in str(
                    destination.render()
                )
                await pilot.press("ctrl+s")
                assert await asyncio.to_thread(started[second].wait, 2)
                await pilot.pause(0.3)
                assert [bar.progress for bar in screen.query(ProgressBar)] == [
                    25,
                    25,
                ]
                await pilot.press("space", "D")
                await pilot.pause()
                assert isinstance(app.screen, DownloadsScreen)
                assert len(app.screen.query(ProgressBar)) == 2
                assert all(not job.done for job in app._media_downloads)
                assert [
                    job.selection.episode for job in app._media_downloads
                ] == episodes
            finally:
                finish.set()
                await app.workers.wait_for_complete()

    asyncio.run(run())
    discover.assert_awaited_once_with(collection, service)


def test_space_routes_media_without_article_network_request(
    service, monkeypatch
):
    instance = MagicMock(
        side_effect=AssertionError("article lookup must not run")
    )
    monkeypatch.setattr("kiosque.tui.raindrop.Website.instance", instance)
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            entry = bookmark()
            await app.query_one(VerticalScroll).mount(entry)
            entry.focus()
            await pilot.press("space")
            await pilot.pause()
            assert isinstance(app.screen, MediaModalScreen)
            await pilot.press("space")
            assert not isinstance(app.screen, MediaModalScreen)
            assert entry.has_focus

    asyncio.run(run())
    instance.assert_not_called()


@pytest.mark.parametrize(
    "url",
    [
        "https://x.com/example/status/5678",
        "https://twitter.com/example/status/5678",
        "https://bsky.app/profile/example.bsky.social/post/example1",
    ],
)
def test_social_post_space_reads_text_and_m_looks_for_media(
    service, monkeypatch, url
):
    body = "A post with no video."
    x_photo = "https://pbs.twimg.com/media/photo.jpg?name=orig"
    bsky_photo = "https://cdn.bsky.app/img/feed_thumbnail/plain/photo"
    source = Image.new("RGB", (1244, 262), "red")
    load_image = AsyncMock(return_value=source)

    class NativeImage(Static):
        def __init__(self, image, **kwargs):
            super().__init__("native image", **kwargs)
            self.image = image

    monkeypatch.setattr("kiosque.tui.preview._load_image", load_image)
    monkeypatch.setattr("kiosque.tui.preview._native_image", NativeImage)
    monkeypatch.setattr(
        "kiosque.website.twitter._fetch",
        lambda _: {
            "author": {"name": "Example", "screen_name": "example"},
            "text": body,
            "media": {"photos": [{"url": x_photo}]},
        },
    )
    get_post = MagicMock()
    get_post.return_value.json.return_value = {
        "thread": {
            "post": {
                "uri": "at://did:plc:example/app.bsky.feed.post/example1",
                "author": {
                    "handle": "example.bsky.social",
                    "did": "did:plc:example",
                },
                "record": {"text": body, "createdAt": "2026-01-01T00:00:00Z"},
                "embed": {"images": [{"alt": "Photo", "thumb": bsky_photo}]},
            },
            "replies": [
                {
                    "post": {
                        "uri": "at://did:plc:example/app.bsky.feed.post/example2",
                        "author": {
                            "handle": "example.bsky.social",
                            "did": "did:plc:example",
                        },
                        "record": {"text": "The author's next post."},
                    }
                }
            ],
        }
    }
    monkeypatch.setattr("kiosque.website.bluesky.get_with_retry", get_post)
    discover = AsyncMock(side_effect=ValueError("No video in this post"))
    monkeypatch.setattr(service, "discover", discover)
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            entry = bookmark(url)
            await app.query_one(VerticalScroll).mount(entry)
            entry.focus()
            await pilot.press("space")
            await pilot.pause()
            assert isinstance(app.screen, MarkdownModalScreen)
            photo_url = bsky_photo if "bsky.app" in url else x_photo
            expected = f"{body}\n\n![Photo](<{photo_url}>)"
            if "bsky.app" in url:
                expected += "\n\n---\n\nThe author's next post."
            assert app.screen.content == expected
            await app.workers.wait_for_complete()
            photo = app.screen.query_one(RemotePhoto)
            assert photo.query_one(NativeImage).image is source
            load_image.assert_awaited_once_with(photo_url)
            discover.assert_not_awaited()
            await pilot.press("space", "m")
            await pilot.pause()
            assert isinstance(app.screen, MediaModalScreen)
            discover.assert_awaited_once_with(url, force=False)

    asyncio.run(run())
    if "bsky.app" in url:
        get_post.assert_called_once_with(
            "https://public.api.bsky.app/xrpc/app.bsky.feed.getPostThread",
            params={
                "uri": "at://example.bsky.social/app.bsky.feed.post/example1",
                "depth": 4,
                "parentHeight": 1000,
            },
        )
    else:
        get_post.assert_not_called()


def test_without_native_graphics_photo_can_open_in_browser(
    service, monkeypatch
):
    url = "https://pbs.twimg.com/media/photo.jpg"
    monkeypatch.setattr("kiosque.tui.preview._native_image", None)
    load_image = AsyncMock()
    monkeypatch.setattr("kiosque.tui.preview._load_image", load_image)
    app = make_app(service)
    browser = MagicMock()
    monkeypatch.setattr(app, "open_url", browser)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            app.push_screen(MarkdownModalScreen(f"![Photo](<{url}>)"))
            await pilot.pause()
            photo = app.screen.query_one(RemotePhoto)
            assert await pilot.click(photo.query_one(Button), offset=(4, 1))
            browser.assert_called_once_with(url)
            load_image.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize("success", [True, False])
def test_preview_link_opens_in_kiosque_or_replaces_post(
    service, monkeypatch, success
):
    post = "https://x.com/example/status/5678"
    article = "https://example.org/article"
    site = MagicMock()
    site.full_text.side_effect = lambda url: (
        f"[Article]({article})" if url == post else "# The article"
    )
    monkeypatch.setattr("kiosque.tui.raindrop.Website.instance", lambda _: site)
    monkeypatch.setattr(
        "kiosque.tui.tui.validate_raindrop_config", lambda: None
    )
    monkeypatch.setattr("kiosque.tui.tui.validate_github_config", lambda: None)
    app = make_app(service)
    api = object.__new__(RaindropAPI)
    request = httpx.Request("PUT", "https://api.raindrop.io/rest/v1/raindrop/1")
    put = AsyncMock(
        return_value=httpx.Response(
            200 if success else 500,
            request=request,
            json={
                "item": {
                    "_id": 1,
                    "title": article,
                    "link": article,
                    "created": "2026-01-01T00:00:00Z",
                    "lastUpdate": "2026-01-01T00:00:00Z",
                    "collection": {"_id": 0},
                    "tags": ["reading"],
                    "type": "article",
                    "user": {},
                }
            },
        )
    )
    api.async_client = MagicMock(put=put)
    browser = MagicMock()
    monkeypatch.setattr(app, "open_url", browser)
    notify = MagicMock()
    monkeypatch.setattr(app, "notify", notify)

    async def click_link(pilot):
        document = app.screen.query_one(Markdown)
        document.post_message(Markdown.LinkClicked(document, article))
        await pilot.pause()
        assert isinstance(app.screen, LinkActions)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            app.raindrop_client = api
            entry = bookmark(post)
            await app.query_one(VerticalScroll).mount(entry)
            entry.focus()
            await pilot.press("space")
            await pilot.pause()
            await click_link(pilot)
            await pilot.click("#browser")
            browser.assert_called_once_with(article)
            await click_link(pilot)
            await pilot.click("#preview")
            await pilot.pause()
            assert isinstance(app.screen, MarkdownModalScreen)
            assert app.screen.content == "# The article"
            put.assert_not_awaited()
            await pilot.press("space")
            await click_link(pilot)
            assert await pilot.click("#replace", offset=(8, 1))
            await pilot.pause()
            assert put.await_count == 1, notify.call_args_list
            assert entry.url == (article if success else post)
            assert entry.item_id == 1
            assert isinstance(app.screen, MarkdownModalScreen) is not success
            if success:
                assert entry.tags == ["reading"]

    asyncio.run(run())
    put.assert_awaited_once_with(
        str(request.url),
        json={
            "link": article,
            "title": article,
            "excerpt": "",
            "pleaseParse": {},
        },
    )


def test_unsupported_preview_does_not_open_media_picker(service, monkeypatch):
    monkeypatch.setattr(
        "kiosque.tui.raindrop.Website.instance",
        MagicMock(side_effect=ValueError("Unsupported URL")),
    )
    discover = AsyncMock(side_effect=ValueError("No embedded media"))
    monkeypatch.setattr(service, "discover", discover)
    app = make_app(service)
    notify = MagicMock()
    monkeypatch.setattr(app, "notify", notify)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            entry = bookmark("https://example.org/article")
            await app.query_one(VerticalScroll).mount(entry)
            entry.focus()
            await pilot.press("space")
            await pilot.pause()
            assert not isinstance(app.screen, MediaModalScreen)
            assert entry.has_focus
            discover.assert_not_called()
            assert notify.call_args is not None
            assert notify.call_args.args == ("No preview available",)
            assert notify.call_args.kwargs["severity"] == "warning"
            await pilot.press("m")
            await pilot.pause()
            assert isinstance(app.screen, MediaModalScreen)
            discover.assert_awaited_once()

    asyncio.run(run())


def test_nyt_article_space_reads_text_and_m_looks_for_media(
    service, monkeypatch
):
    url = "https://www.nytimes.com/2026/12/19/opinion/example.html"
    full_text = MagicMock(return_value="# An article")
    monkeypatch.setattr(
        "kiosque.website.nytimes.NewYorkTimes.full_text", full_text
    )
    discover = AsyncMock(side_effect=ValueError("No embedded video"))
    monkeypatch.setattr(service, "discover", discover)
    app = make_app(service)

    async def run():
        async with app.run_test(size=(120, 45)) as pilot:
            entry = bookmark(url)
            await app.query_one(VerticalScroll).mount(entry)
            entry.focus()
            await pilot.press("space")
            await pilot.pause()
            assert isinstance(app.screen, MarkdownModalScreen)
            assert app.screen.content == "# An article"
            full_text.assert_called_once_with(url)
            discover.assert_not_awaited()
            await pilot.press("space", "m")
            await pilot.pause()
            assert isinstance(app.screen, MediaModalScreen)
            discover.assert_awaited_once_with(url, force=False)

    asyncio.run(run())
