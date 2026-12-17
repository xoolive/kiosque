"""Raindrop.io TUI components."""

from __future__ import annotations

import asyncio
import re
import webbrowser
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit

import pyperclip
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Button

from kiosque.api.raindrop import RaindropItem
from kiosque.core.media import has_media_extractor
from kiosque.core.media_collection import is_france_tv_collection
from kiosque.core.website import Website

if TYPE_CHECKING:
    from .tui import Kiosque


class Entry(Button):
    """Entry for Raindrop.io bookmarks."""

    BINDINGS = [  # noqa: RUF012
        Binding("o,enter", "enter", "Open in browser", show=False),
        ("c", "copy", "Copy URL"),
        ("d", "delete", "Delete"),
        ("e", "archive", "Archive"),
        Binding("space", "preview", "Preview"),
        Binding("m", "media", "Media formats"),
        ("s", "save", "Save"),
        ("*", "star_github", "Star on GitHub"),
        ("t", "edit_tags", "Edit tags"),
    ]

    def __init__(self, elt: RaindropItem):
        self.item_id = elt.id_
        super().__init__()
        self.set_item(elt)

    def set_item(self, item: RaindropItem) -> None:
        from .tui import parse_github_url

        self.title = item.title
        self.url = str(item.link)
        self.added = item.created
        self.excerpt = item.excerpt or ""
        self.tags = item.tags
        self._github_repo = parse_github_url(self.url)
        self._is_starred: bool | None = None

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        """Check if an action is available.

        This controls both whether the action can be executed and whether
        it appears in the footer.
        """
        if action == "star_github":
            # Only enable/show for GitHub URLs when configured
            has_github = (
                hasattr(self.app, "github_client")
                and self.app.github_client is not None
            )
            return self._github_repo is not None and has_github
        return True

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Entry):
            return self.item_id == other.item_id
        return False

    def __hash__(self) -> int:
        return self.item_id

    def match(self, pattern: str) -> bool:
        if pattern == "":
            return True
        if next(re.finditer(pattern, self.title, re.IGNORECASE), None):
            return True
        if next(re.finditer(pattern, self.url, re.IGNORECASE), None):
            return True
        # Search in tags (with or without # prefix)
        for tag in self.tags:
            if next(re.finditer(pattern, tag, re.IGNORECASE), None):
                return True
        return False

    def on_focus(self) -> None:
        """Refresh bindings when entry gets focus to update footer."""
        self.refresh_bindings()

    def compose(self) -> ComposeResult:
        from .tui import TextDisplay

        yield Horizontal(
            TextDisplay(self.title, id="title", overflow="ellipsis"),
            TextDisplay(f"{self.added:%d %b %y}", id="date"),
            id="entrytitle",
        )
        yield TextDisplay(
            f"#{', #'.join(self.tags)}" if len(self.tags) else "", id="tags"
        )
        yield TextDisplay(self.url, id="url", overflow="ellipsis")
        yield TextDisplay(self.excerpt, id="excerpt")

    def action_copy(self) -> None:
        pyperclip.copy(self.url)

    def action_enter(self) -> None:
        webbrowser.open(self.url)

    async def action_archive(self) -> None:
        self.notify(f"Archive entry {self.item_id}")
        self.add_class("fading")
        self.app.screen.focus_next()
        await self.app.archive_raindrop(self)  # type: ignore

    async def action_delete(self) -> None:
        self.notify(f"Delete entry {self.item_id}")
        self.add_class("fading")
        self.app.screen.focus_next()
        await self.app.delete_raindrop(self)  # type: ignore

    async def action_preview(self) -> None:
        await preview_url(cast("Kiosque", self.app), self.url, entry=self)

    def action_media(self) -> None:
        """Explicitly discover media, including videos embedded in articles."""
        self.app.preview_media(self.url)  # type: ignore

    async def action_star_github(self) -> None:
        """Star a GitHub repository (only shown for GitHub URLs)."""
        if not self._github_repo:
            return

        if not hasattr(self.app, "github_client") or not self.app.github_client:  # type: ignore
            self.notify("GitHub not configured", severity="warning")
            return

        owner, repo = self._github_repo

        # Show immediate feedback with real delay to allow rendering
        self.notify(f"Checking {owner}/{repo}...")
        await asyncio.sleep(0.1)  # Small real delay for UI rendering

        # Check if already starred
        if self._is_starred is None:
            try:
                self._is_starred = (
                    await self.app.github_client.is_starred_async(owner, repo)
                )  # type: ignore
            except Exception:
                self._is_starred = False

        if self._is_starred:
            self.notify(
                f"{owner}/{repo} already starred", severity="information"
            )
            return

        # Star the repository
        self.notify(f"Starring {owner}/{repo}...")
        await asyncio.sleep(0.1)  # Small real delay for UI rendering

        try:
            await self.app.github_client.star_repo_async(owner, repo)  # type: ignore
            self._is_starred = True
            self.notify(f"⭐ Starred {owner}/{repo}")
            await asyncio.sleep(0.1)  # Small real delay for UI rendering

            # Refresh GitHub tab if it exists
            await self.app._refresh_github()  # type: ignore
            self.app.update_counts()  # type: ignore

            self.notify("✓ GitHub tab updated")
        except Exception as e:
            self.notify(f"Error starring repository: {e}", severity="error")

    async def action_save(self) -> None:
        try:
            instance = Website.instance(self.url)
        except ValueError:
            self.notify(
                "No exporter available for this URL", severity="warning"
            )
            return
        self.notify("Saving...")
        try:
            await asyncio.to_thread(instance.write_text, self.url)
            self.notify("✓ Saved")
        except Exception as e:
            self.notify(f"Error saving: {e}", severity="error")

    def action_edit_tags(self) -> None:
        """Edit tags for this bookmark."""
        # Get the search bar and switch it to tag mode
        search_bar = self.app.query_one("SearchBar")  # type: ignore
        search_bar.enter_tag_mode(self)


def social_post_url(url: str) -> str | None:
    parsed = urlsplit(url)
    if parsed.hostname in {
        "x.com",
        "www.x.com",
        "twitter.com",
        "www.twitter.com",
    } and re.fullmatch(r"/[^/]+/status/\d+/?", parsed.path):
        return parsed._replace(netloc="x.com").geturl()
    if parsed.hostname == "bsky.app" and re.fullmatch(
        r"/profile/[^/]+/post/[^/]+/?", parsed.path
    ):
        return url
    return None


async def preview_url(
    app: Kiosque, url: str, *, entry: Entry | None = None
) -> None:
    from .tui import MarkdownModalScreen, parse_github_url

    repo = parse_github_url(url)
    if repo and app.github_client:
        app.notify("Loading GitHub README...")
        try:
            readme = await app.github_client.get_readme_async(*repo)
            if readme:
                title = entry.title if entry else "/".join(repo)
                frontmatter = (
                    f"---\ntitle: {title}\ndescription: {'/'.join(repo)}\n"
                    f"url: {url}\n---\n\n"
                )
                app.push_screen(
                    MarkdownModalScreen(frontmatter + readme, source_url=url)
                )
            else:
                app.notify("No README found", severity="warning")
        except Exception as exc:
            app.notify(f"Error loading GitHub README: {exc}", severity="error")
        return

    # Social URLs match yt-dlp even without a video; read the post first.
    social = social_post_url(url)
    if social is None and (
        is_france_tv_collection(url)
        or await asyncio.to_thread(has_media_extractor, url)
    ):
        app.preview_media(url)
        return

    target = social or url
    try:
        instance = await asyncio.to_thread(Website.instance, target)
    except ValueError:
        app.notify("No preview available", severity="warning")
        return
    except Exception as exc:
        app.notify(f"Error loading preview: {exc}", severity="error")
        return

    app.notify("Loading preview...")
    try:
        content = await asyncio.to_thread(instance.full_text, target)
        app.push_screen(
            MarkdownModalScreen(
                content,
                source_url=target,
                social_entry=entry if social else None,
            )
        )
    except Exception as exc:
        app.notify(f"Error loading preview: {exc}", severity="error")
