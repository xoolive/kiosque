from __future__ import annotations

import asyncio
import logging
import re
from typing import ClassVar
from urllib.parse import urljoin

from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, VerticalScroll
from textual.logging import TextualHandler
from textual.screen import ModalScreen
from textual.widgets import (
    Footer,
    Header,
    Input,
    Static,
    TabbedContent,
    TabPane,
)

from kiosque.api.github import GitHubAPI
from kiosque.api.raindrop import RaindropAPI
from kiosque.core.config import (
    validate_github_config,
    validate_media_config,
    validate_proxy_config,
    validate_raindrop_config,
    validate_tui_config,
)
from kiosque.core.markdown import web_url
from kiosque.core.media import (
    DownloadCancelled,
    DownloadSelection,
    MediaService,
)
from kiosque.core.website import Website
from kiosque.tui.github import GitHubEntry
from kiosque.tui.media import DownloadsScreen, MediaDownload, MediaModalScreen
from kiosque.tui.preview import (
    LinkAction,
    LinkActions,
    PreviewViewer,
    prepare_native_images,
)
from kiosque.tui.raindrop import Entry, preview_url, social_post_url

logging.basicConfig(handlers=[TextualHandler()])


def parse_github_url(url: str) -> tuple[str, str] | None:
    """Parse a GitHub URL to extract owner and repo name.

    Args:
        url: GitHub URL (various formats supported)

    Returns:
        Tuple of (owner, repo) or None if not a valid GitHub repo URL
    """
    patterns = [
        # https://github.com/owner/repo or .git
        r"github\.com/([^/]+)/([^/]+?)(?:\.git)?(?:/.*)?$",
        r"github\.com/([^/]+)/([^/]+)",  # Simple pattern
    ]

    for pattern in patterns:
        match = re.search(pattern, url, re.IGNORECASE)
        if match:
            owner, repo = match.groups()
            # Clean up repo name (remove .git, trailing slashes, etc)
            repo = repo.rstrip("/").replace(".git", "")
            return (owner, repo)

    return None


class TextDisplay(Static):
    def __init__(self, text, id=None, **kwargs):
        self.text = text
        self.kwargs = kwargs
        super().__init__(id=id)

    def compose(self) -> ComposeResult:
        yield Static(Text(self.text, **self.kwargs))


class SearchBar(Input):
    BINDINGS = [  # noqa: RUF012
        Binding("c-c", "clear", show=False),
        Binding("escape", "clear", show=False),
    ]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.tag_mode = False
        self.tag_entry: Entry | None = None
        self.original_tags: list[str] = []

    def enter_tag_mode(self, entry: Entry) -> None:
        """Enter tag editing mode for the given entry."""
        self.tag_mode = True
        self.tag_entry = entry
        self.original_tags = entry.tags.copy()
        # Populate with current tags
        self.value = " ".join(f"#{tag}" for tag in entry.tags)
        self.placeholder = "Edit tags (space-separated, with or without #)"
        self.focus()

    def exit_tag_mode(self) -> None:
        """Exit tag editing mode."""
        self.tag_mode = False
        self.tag_entry = None
        self.original_tags = []
        self.value = ""
        self.placeholder = "Search..."
        # Trigger filter to show all items again
        if hasattr(self.app, "filter_items"):
            self.app.filter_items()  # type: ignore

    def parse_tags(self, tag_string: str) -> list[str]:
        """Parse tags from input string.

        Supports:
        - Space-separated: python javascript rust
        - Comma-separated: python, javascript, rust
        - With # prefix: #python #javascript #rust
        - Mixed: #python, javascript rust
        """
        # Remove extra whitespace and split by both space and comma
        tag_string = tag_string.strip()
        if not tag_string:
            return []

        # Replace commas with spaces and split
        parts = tag_string.replace(",", " ").split()

        # Remove # prefix if present and filter empty strings
        tags = [tag.lstrip("#") for tag in parts if tag.strip()]

        # Remove duplicates while preserving order
        seen = set()
        unique_tags = []
        for tag in tags:
            if tag and tag not in seen:
                seen.add(tag)
                unique_tags.append(tag)

        return unique_tags

    async def on_key(self, event: events.Key) -> None:
        """Handle key events, especially Enter in tag mode."""
        if event.key == "enter" and self.tag_mode:
            event.prevent_default()
            event.stop()
            await self.submit_tags()

    async def submit_tags(self) -> None:
        """Submit the edited tags."""
        if not self.tag_entry:
            return

        # Parse tags from input
        new_tags = self.parse_tags(self.value)

        # Update tags via API
        entry = self.tag_entry
        entry_to_focus = entry  # Save reference before exit
        self.exit_tag_mode()

        try:
            self.app.notify(f"Updating tags for {entry.title[:30]}...")  # type: ignore
            await self.app.update_raindrop_tags(entry, new_tags)  # type: ignore
            # Format success message
            tags_display = (
                ", ".join(f"#{t}" for t in new_tags) if new_tags else "(none)"
            )
            self.app.notify(f"✓ Tags updated: {tags_display}")  # type: ignore
        except Exception as e:
            self.app.notify(f"Error updating tags: {e}", severity="error")  # type: ignore
            # Restore original tags on error
            entry.tags = self.original_tags

        # Refocus the entry
        entry_to_focus.focus()

    async def action_clear(self) -> None:
        if self.tag_mode:
            # Cancel tag editing
            entry_to_focus = self.tag_entry
            self.exit_tag_mode()
            # Refocus the entry
            if entry_to_focus:
                entry_to_focus.focus()
            return

        self.clear()
        # Get the active tab's container
        try:
            tabbed = self.app.query_one(TabbedContent)
            active_pane = tabbed.get_child_by_id(tabbed.active)
            container = active_pane.query_one(VerticalScroll)
            for child in container.children:
                child.focus()
                break
        except Exception:
            # Fallback for non-tabbed layout
            container = self.app.query_one(VerticalScroll)
            for child in container.children:
                child.focus()
                break


class MarkdownModalScreen(ModalScreen):
    BINDINGS: ClassVar = [
        Binding("space", "close", "Close preview"),
        Binding("s", "save", "Save"),
    ]

    def __init__(
        self,
        markdown_text: str,
        *,
        source_url: str = "",
        social_entry: Entry | None = None,
        **kwargs,
    ):
        self.markdown_text = markdown_text
        self.source_url = source_url
        self.social_entry = social_entry
        # Parse YAML frontmatter if present
        self.metadata = {}
        self.content = markdown_text

        if markdown_text.startswith("---\n"):
            parts = markdown_text.split("---\n", 2)
            if len(parts) >= 3:
                # Extract metadata from frontmatter
                frontmatter = parts[1]
                for line in frontmatter.strip().split("\n"):
                    if ": " in line:
                        key, value = line.split(": ", 1)
                        self.metadata[key.strip()] = value.strip()
                # Content is everything after the second ---
                self.content = parts[2].strip()

        super().__init__(**kwargs)

    def compose(self) -> ComposeResult:
        # If we have metadata, display it nicely above the content
        if self.metadata:
            # Build a nice header with metadata
            header_lines = []
            if "title" in self.metadata:
                header_lines.append(f"# {self.metadata['title']}\n")
            if "author" in self.metadata:
                header_lines.append(f"**By {self.metadata['author']}**")
            if "date" in self.metadata:
                header_lines.append(f" · {self.metadata['date']}")
            if "author" in self.metadata or "date" in self.metadata:
                header_lines.append("\n\n")
            if "description" in self.metadata:
                header_lines.append(f"*{self.metadata['description']}*\n\n")
            if "url" in self.metadata:
                header_lines.append("---\n\n")

            formatted_content = "".join(header_lines) + self.content
        else:
            formatted_content = self.markdown_text
        yield PreviewViewer(formatted_content, show_table_of_contents=False)

    def action_close(self):
        self.dismiss()

    @on(PreviewViewer.LinkSelected)
    def on_preview_link(self, event: PreviewViewer.LinkSelected) -> None:
        event.stop()
        base = self.source_url or self.metadata.get("url", "")
        try:
            target = urljoin(base, event.href) if web_url(base) else event.href
        except ValueError:
            target = ""
        if not web_url(target):
            self.notify("Only web links can be opened", severity="warning")
            return
        app = self.app
        entry = self.social_entry
        can_replace = (
            isinstance(app, Kiosque)
            and app.raindrop_client is not None
            and entry is not None
            and entry.is_mounted
            and social_post_url(entry.url) == self.source_url
            and target != self.source_url
        )

        async def choose(action: LinkAction | None) -> None:
            if action == "browser":
                app.open_url(target)
            elif action == "preview" and isinstance(app, Kiosque):
                await preview_url(app, target)
            elif (
                action == "replace"
                and can_replace
                and entry
                and isinstance(app, Kiosque)
            ):
                if await app.replace_raindrop_link(entry, target):
                    self.dismiss()

        app.push_screen(LinkActions(target, can_replace=can_replace), choose)

    async def action_save(self) -> None:
        url = self.metadata.get("url")
        if not url:
            self.notify("No URL in content", severity="warning")
            return
        try:
            instance = Website.instance(url)
        except ValueError:
            self.notify(
                "No exporter available for this URL", severity="warning"
            )
            return
        self.notify("Saving...")
        try:
            await asyncio.to_thread(instance.write_text, url)
            self.notify("✓ Saved")
        except Exception as e:
            self.notify(f"Error saving: {e}", severity="error")


class Kiosque(App):
    CSS_PATH = "kiosque.tcss"
    BINDINGS = [  # noqa: RUF012
        ("q", "quit", "Quit"),
        Binding("/", "search", "Search"),
        Binding("g", "top", "Top", show=False),
        Binding("G", "bottom", "Bottom", show=False),
        Binding("j", "down", "Down", show=False),
        Binding("k", "up", "Up", show=False),
        Binding("ctrl+d", "down(5)", "Down by 5", show=False),
        Binding("ctrl+u", "up(5)", "Up by 5", show=False),
        ("r", "refresh", "Refresh"),
        Binding("D", "downloads", "Downloads"),
        Binding("1", "switch_tab('raindrop-tab')", "Raindrop", show=False),
        Binding("2", "switch_tab('github-tab')", "GitHub", show=False),
    ]

    def __init__(self):
        super().__init__()
        self.raindrop_client: RaindropAPI | None = None
        self.github_client: GitHubAPI | None = None
        self.has_raindrop = False
        self.has_github = False
        self._search_timer: asyncio.TimerHandle | None = None
        self._media_service: MediaService | None = None
        self._media_downloads: list[MediaDownload] = []
        self._download_slots = asyncio.Semaphore(3)
        self._raindrop_lock = asyncio.Lock()

    @property
    def media_service(self) -> MediaService:
        if self._media_service is None:
            proxy = validate_proxy_config()
            self._media_service = MediaService(
                validate_media_config(), proxy=proxy.url if proxy else None
            )
        return self._media_service

    def preview_media(self, url: str) -> None:
        self.push_screen(
            MediaModalScreen(
                url,
                self.media_service,
                self._media_downloads,
                self.start_media_download,
            )
        )

    def action_downloads(self) -> None:
        self.push_screen(DownloadsScreen(self._media_downloads))

    def start_media_download(
        self, url: str, selection: DownloadSelection, title: str = ""
    ) -> MediaDownload:
        for job in self._media_downloads:
            if job.url == url and not job.done:
                return job
        # Keep recent results for reopening a picker, without unbounded history.
        completed = [job for job in self._media_downloads if job.done]
        recent = {id(job) for job in completed[-19:]}
        self._media_downloads[:] = [
            job
            for job in self._media_downloads
            if not job.done or id(job) in recent
        ]
        job = MediaDownload(url, selection, title=title, status="Queued…")
        self._media_downloads.append(job)

        async def download() -> None:
            try:
                async with self._download_slots:
                    if job.cancel.is_set():
                        raise DownloadCancelled()
                    destination = await asyncio.to_thread(
                        self.media_service.download,
                        url,
                        selection,
                        job.cancel,
                        job.report,
                    )
                job.status = f"Saved to {destination}"
                self.notify(job.status, title="Media download")
            except DownloadCancelled:
                job.status = "Download cancelled"
                self.notify(job.status, title="Media download")
            except asyncio.CancelledError:
                job.cancel.set()
                job.status = "Cancellation requested"
                raise
            except Exception as exc:
                job.status = f"Download failed: {exc}"
                self.notify(
                    job.status, severity="error", title="Media download"
                )
            finally:
                job.done = True

        self.run_worker(
            download(), group="media-downloads", exit_on_error=False
        )
        return job

    def on_unmount(self) -> None:
        for job in self._media_downloads:
            if not job.done:
                job.cancel.set()

    def on_load(self, event: events.Load) -> None:
        """Sent before going in to application mode."""
        # Check which services are configured
        raindrop_config = validate_raindrop_config()
        github_config = validate_github_config()

        if raindrop_config:
            self.raindrop_client = RaindropAPI()
            self.has_raindrop = True

        if github_config:
            self.github_client = GitHubAPI()
            self.has_github = True

        if not self.has_raindrop and not self.has_github:
            raise RuntimeError(
                "No bookmark services configured. "
                "Please configure Raindrop.io or GitHub in kiosque.conf."
            )

    def action_search(self) -> None:
        self.query_one(Input).focus()

    def action_switch_tab(self, tab_id: str) -> None:
        """Switch to the specified tab."""
        try:
            tabbed = self.query_one(TabbedContent)
            tabbed.active = tab_id
        except Exception:
            pass

    @on(Input.Changed)
    def schedule_filter(self) -> None:
        """Schedule filter with debouncing - 300ms after last keystroke."""
        # Don't filter if SearchBar is in tag mode
        search_bar = self.query_one(SearchBar)
        if search_bar.tag_mode:
            return

        # Cancel any existing timer
        if self._search_timer is not None:
            self._search_timer.cancel()

        # Schedule new filter execution after 300ms
        loop = asyncio.get_event_loop()
        self._search_timer = loop.call_later(0.3, self.filter_items)

    def filter_items(self) -> None:
        search_key = self.query_one(Input).value

        # Filter in all containers (both tabs if present)
        containers = []
        try:
            # Try tabbed layout
            if self.has_raindrop:
                pane = self.query_one("#raindrop-tab")
                containers.append(pane.query_one(VerticalScroll))
            if self.has_github:
                pane = self.query_one("#github-tab")
                containers.append(pane.query_one(VerticalScroll))
        except Exception:
            # Fallback for non-tabbed layout
            try:
                containers.append(self.query_one(VerticalScroll))
            except Exception:
                return

        # Apply filter to all containers
        for container in containers:
            for entry in container.children:
                if isinstance(entry, (Entry, GitHubEntry)):
                    if entry.match(search_key):
                        entry.remove_class("hidden")
                    else:
                        entry.add_class("hidden")

    async def on_mount(self) -> None:
        # Progressive loading: render UI immediately, then load data
        # Load Raindrop first (faster), then GitHub (slower)
        if self.has_raindrop:
            # Load Raindrop immediately to give user quick feedback
            self._raindrop_task = asyncio.create_task(self._refresh_raindrop())

        if self.has_github:
            # Load GitHub after a small delay to not block Raindrop
            self._github_task = asyncio.create_task(
                self._delayed_github_refresh()
            )

        # Set up auto-refresh timer
        tui_config = validate_tui_config()
        self.timer = self.set_interval(
            tui_config.refresh_interval, self.action_refresh
        )

    async def _delayed_github_refresh(self) -> None:
        """Load GitHub stars with a small delay to prioritize Raindrop."""
        await asyncio.sleep(0.1)  # Small delay to let Raindrop render first
        await self._refresh_github()

    async def delete_raindrop(self, entry: Entry) -> None:
        """Delete a Raindrop entry."""
        if not self.raindrop_client:
            return
        c = await self.raindrop_client.async_client.delete(
            f"https://api.raindrop.io/rest/v1/raindrop/{entry.item_id}"
        )
        c.raise_for_status
        entry.remove()
        self.update_counts()

    async def archive_raindrop(self, entry: Entry) -> None:
        """Archive a Raindrop entry."""
        if not self.raindrop_client:
            return
        await self.raindrop_client.async_action("archive", entry.item_id)
        entry.remove()
        self.update_counts()

    async def update_raindrop_tags(self, entry: Entry, tags: list[str]) -> None:
        """Update tags for a Raindrop entry."""
        if not self.raindrop_client:
            return
        await self.raindrop_client.update_tags_async(entry.item_id, tags)
        # Update the entry's tags locally
        entry.tags = tags
        # Re-render the entry to show updated tags
        await entry.recompose()

    async def replace_raindrop_link(self, entry: Entry, url: str) -> bool:
        if not self.raindrop_client or not web_url(url):
            return False
        try:
            updated = await self.raindrop_client.replace_link_async(
                entry.item_id, url
            )
        except Exception as exc:
            self.notify(
                f"Could not replace the bookmark: {exc}", severity="error"
            )
            return False
        entry.set_item(updated)
        if entry.is_mounted:
            await entry.recompose()
        self.notify("Post replaced in the reading list")
        return True

    async def unstar_repo(self, entry: GitHubEntry) -> None:
        """Unstar a GitHub repository."""
        if not self.github_client:
            return
        await self.github_client.unstar_repo_async(entry.owner, entry.repo_name)
        entry.remove()
        self.update_counts()

    async def preview_github_readme(self, entry: GitHubEntry) -> None:
        """Preview a GitHub repository's README."""
        if not self.github_client:
            return

        readme = await self.github_client.get_readme_async(
            entry.owner, entry.repo_name
        )
        if readme:
            # Add frontmatter for nice display
            frontmatter = f"""---
title: {entry.title}
description: {entry.description}
url: {entry.url}
---

"""
            modal = MarkdownModalScreen(frontmatter + readme)
            self.push_screen(modal)
        else:
            self.notify("No README found", severity="warning")

    def update_counts(self) -> None:
        """Update the title and tab labels with entry counts."""
        raindrop_count = 0
        github_count = 0

        try:
            if self.has_raindrop:
                try:
                    raindrop_pane = self.query_one("#raindrop-tab")
                    raindrop_container = raindrop_pane.query_one(VerticalScroll)
                    raindrop_count = len(raindrop_container.children)
                except Exception:
                    container = self.query_one("#raindrop-entries")
                    raindrop_count = len(container.children)

            if self.has_github:
                try:
                    github_pane = self.query_one("#github-tab")
                    github_container = github_pane.query_one(VerticalScroll)
                    github_count = len(github_container.children)
                except Exception:
                    container = self.query_one("#github-entries")
                    github_count = len(container.children)
        except Exception:
            pass

        # Update window title with counts
        total = raindrop_count + github_count
        title_parts = [f"Kiosque ({total})"]
        if raindrop_count > 0:
            title_parts.append(f"Raindrop ({raindrop_count})")
        if github_count > 0:
            title_parts.append(f"GitHub ({github_count})")
        self.title = " · ".join(title_parts)

    def compose(self) -> ComposeResult:
        yield Header()

        # Main content area with tabs
        with Container(id="main-content"):
            # Create tabs based on configured services
            if self.has_raindrop and self.has_github:
                with TabbedContent():
                    with TabPane("Raindrop", id="raindrop-tab"):
                        yield VerticalScroll(id="raindrop-entries")
                    with TabPane("GitHub", id="github-tab"):
                        yield VerticalScroll(id="github-entries")
            elif self.has_raindrop:
                yield VerticalScroll(id="raindrop-entries")
            elif self.has_github:
                yield VerticalScroll(id="github-entries")

        # Bottom bar with search and footer
        with Container(id="bottom-bar"):
            yield SearchBar(placeholder="Search...")
            yield Footer()

    def _get_active_container(self) -> VerticalScroll:
        """Get the currently active container."""
        try:
            tabbed = self.query_one(TabbedContent)
            active_pane = tabbed.get_child_by_id(tabbed.active)
            return active_pane.query_one(VerticalScroll)
        except Exception:
            # Fallback for non-tabbed layout
            return self.query_one(VerticalScroll)

    def action_up(self, by=1) -> None:
        container = self._get_active_container()
        for i, entry in enumerate(container.children):
            if entry.has_focus:
                break
        container.children[max(i - by, 0)].focus()

    def action_down(self, by=1) -> None:
        container = self._get_active_container()
        for i, entry in enumerate(container.children):
            if entry.has_focus:
                break
        container.children[min(i + by, len(container.children) - 1)].focus()

    def action_top(self) -> None:
        container = self._get_active_container()
        if len(container.children) > 0:
            container.children[0].focus()

    def action_bottom(self) -> None:
        container = self._get_active_container()
        if len(container.children) > 0:
            container.children[-1].focus()

    async def action_refresh(self, from_scratch=True) -> None:
        """Refresh all configured bookmark sources."""
        # Progressive loading: Raindrop first, then GitHub
        if self.has_raindrop:
            await self._refresh_raindrop()
        if self.has_github:
            await self._refresh_github()

    async def _refresh_raindrop(self) -> None:
        """Show each Raindrop page as it arrives, newest first."""
        client = self.raindrop_client
        if client is None or self._raindrop_lock.locked():
            return
        container = self.query_one("#raindrop-entries", VerticalScroll)
        search = self.query_one(SearchBar)
        known = {
            entry.item_id
            for entry in container.children
            if isinstance(entry, Entry)
        }
        last_new: Entry | None = None
        async with self._raindrop_lock:
            try:
                async for items in client.iter_item_pages_async():
                    pattern = search.value if not search.tag_mode else ""
                    try:
                        re.compile(pattern)
                    except re.error:
                        pattern = ""
                    new_entries = []
                    for item in items:
                        if item.id_ not in known:
                            known.add(item.id_)
                            entry = Entry(item)
                            entry.set_class(
                                bool(pattern) and not entry.match(pattern),
                                "hidden",
                            )
                            new_entries.append(entry)
                    if not new_entries:
                        continue
                    if last_new is not None and last_new.parent is container:
                        await container.mount(*new_entries, after=last_new)
                    elif container.children:
                        await container.mount(*new_entries, before=0)
                    else:
                        await container.mount(*new_entries)
                    last_new = new_entries[-1]
                    self.update_counts()
            except Exception as exc:
                self.notify(f"Raindrop error: {exc}", markup=False)

    async def _refresh_github(self) -> None:
        """Refresh GitHub starred repositories."""
        if not self.github_client:
            return

        try:
            pane = self.query_one("#github-tab")
            container = pane.query_one(VerticalScroll)
        except Exception:
            container = self.query_one("#github-entries")

        try:
            repos = await self.github_client.get_all_starred_repos_async()
        except Exception as exc:
            self.notify(
                f"GitHub error: {exc}".replace("[", "").replace("]", "")
            )
            return

        # Sort by starred date (most recent first)
        repos.sort(key=lambda r: r.starred_at or r.created_at, reverse=True)

        new_entries = []
        for repo in repos:
            entry = GitHubEntry(repo)
            if entry not in container.children:
                new_entries.append(entry)

        # Mount new entries
        if new_entries and len(container.children) > 0:
            for entry in reversed(new_entries):
                await container.mount(entry, before=container.children[0])
        elif new_entries:
            for entry in new_entries:
                await container.mount(entry)

        if len(container.children) > 0 and not self.has_raindrop:
            # Only focus if there's no Raindrop tab (to avoid stealing focus)
            container.children[0].focus()

        # Update counts after loading
        self.update_counts()


def main() -> None:
    prepare_native_images()
    app = Kiosque()
    app.run()


if __name__ == "__main__":
    main()
