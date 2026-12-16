"""Markdown preview widgets for remote posts and articles."""

from __future__ import annotations

import asyncio
import os
import sys
from io import BytesIO
from pathlib import PurePath
from typing import TYPE_CHECKING, ClassVar, Literal
from urllib.parse import urlsplit

from markdown_it import MarkdownIt
from markdown_it.rules_core import StateCore
from markdown_it.token import Token
from PIL import Image, ImageOps
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, Markdown, MarkdownViewer, Static
from textual.widgets.markdown import MarkdownBlock, MarkdownTableOfContents

from kiosque.core.client import async_client
from kiosque.core.markdown import web_url

if TYPE_CHECKING:
    from textual_image.widget import TGPImage

_native_image: type[TGPImage] | None = None
_IMAGE_HOSTS = {"pbs.twimg.com", "cdn.bsky.app"}
_MAX_DOWNLOAD = 8 * 1024**2
_MAX_PIXELS = 20_000_000


def prepare_native_images() -> None:
    """Probe a compatible terminal before Textual takes over stdin."""
    global _native_image
    if not (
        os.environ.get("TERM_PROGRAM") == "ghostty"
        or os.environ.get("TERM") in {"xterm-ghostty", "xterm-kitty"}
    ):
        return
    if not (
        sys.__stdin__
        and sys.__stdin__.isatty()
        and sys.__stdout__
        and sys.__stdout__.isatty()
    ):
        return
    from textual_image.renderable.tgp import query_terminal_support
    from textual_image.widget import TGPImage

    if query_terminal_support():
        _native_image = TGPImage


def _image_url(url: str) -> bool:
    if not web_url(url):
        return False
    parsed = urlsplit(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname in _IMAGE_HOSTS
        and parsed.port in {None, 443}
    )


def _image_blocks(state: StateCore) -> None:
    """Promote standalone social photos to widgets, not file navigation."""
    tokens = state.tokens
    result: list[Token] = []
    i = 0
    while i < len(tokens):
        if i + 2 < len(tokens) and tokens[i].type == "paragraph_open":
            images = tokens[i + 1].children
            if (
                images
                and len(images) == 1
                and images[0].type == "image"
                and _image_url(str(images[0].attrGet("src") or ""))
                and tokens[i + 2].type == "paragraph_close"
            ):
                image = images[0]
                block = Token("remote_photo", "img", 0)
                block.attrs = image.attrs.copy()
                block.content = image.content
                block.map = tokens[i].map
                result.append(block)
                i += 3
                continue
        result.append(tokens[i])
        i += 1
    state.tokens = result


def _parser() -> MarkdownIt:
    parser = MarkdownIt("gfm-like")
    parser.core.ruler.after("inline", "kiosque_photos", _image_blocks)
    return parser


def _decode(data: bytearray) -> Image.Image:
    with Image.open(BytesIO(data)) as original:
        if original.width * original.height > _MAX_PIXELS:
            raise ValueError("Photo is too large")
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.thumbnail((1920, 1440))
        return image


async def _load_image(url: str) -> Image.Image:
    if not _image_url(url):
        raise ValueError("Unsupported photo URL")
    data = bytearray()
    async with async_client.stream(
        "GET", url, follow_redirects=False, timeout=10.0
    ) as response:
        response.raise_for_status()
        if not response.headers.get("content-type", "").startswith("image/"):
            raise ValueError("Expected a photo")
        async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
            if len(data) + len(chunk) > _MAX_DOWNLOAD:
                raise ValueError("Photo is too large")
            data.extend(chunk)
    return await asyncio.to_thread(_decode, data)


class RemotePhoto(MarkdownBlock):
    DEFAULT_CSS = """
    RemotePhoto { height: auto; margin-bottom: 1; }
    RemotePhoto Static { height: auto; }
    RemotePhoto .native-photo {
        width: auto;
        height: auto;
        max-width: 100%;
        max-height: 28;
    }
    """

    def __init__(self, markdown: PreviewMarkdown, token: Token) -> None:
        super().__init__(markdown, token)
        self._slots = markdown.image_slots
        self.url = str(token.attrGet("src") or "")
        self.alt = token.content or "Photo"
        self._photo: TGPImage | None = None

    def compose(self) -> ComposeResult:
        label = f"Loading {self.alt}…" if _native_image else self.alt
        yield Static(label, markup=False)
        button = Button("Open photo in browser")
        button.display = _native_image is None
        yield button

    def on_mount(self) -> None:
        if _native_image is not None:
            self.run_worker(self._load(_native_image))

    async def _load(self, widget: type[TGPImage]) -> None:
        label = self.query_one(Static)
        try:
            async with self._slots:
                image = await _load_image(self.url)
            self._photo = widget(image, classes="native-photo")
            await self.mount(self._photo)
        except Exception:
            label.update(f"Photo unavailable: {self.alt}")
            self.query_one(Button).display = True
        else:
            await label.remove()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.app.open_url(self.url)

    def on_unmount(self) -> None:
        if self._photo is not None:
            self._photo.image = None


class PreviewMarkdown(Markdown):
    def __init__(self) -> None:
        super().__init__(parser_factory=_parser, open_links=False)
        self.image_slots = asyncio.Semaphore(4)

    def unhandled_token(self, token: Token) -> MarkdownBlock | None:
        if token.type == "remote_photo":
            return RemotePhoto(self, token)
        return super().unhandled_token(token)


class PreviewViewer(MarkdownViewer):
    class LinkSelected(Message):
        def __init__(self, href: str) -> None:
            super().__init__()
            self.href = href

    def compose(self) -> ComposeResult:
        document = PreviewMarkdown()
        document.can_focus = True
        yield document
        yield MarkdownTableOfContents(document)

    async def go(self, location: str | PurePath) -> None:
        # A preview contains Markdown, not local files. Keep anchor navigation.
        href = str(location)
        if href.startswith("#"):
            await super().go(href)
        else:
            self.post_message(self.LinkSelected(href))


LinkAction = Literal["preview", "browser", "replace"]


class LinkActions(ModalScreen[LinkAction | None]):
    DEFAULT_CSS = """
    LinkActions { align: center middle; }
    #link-actions {
        width: 70;
        max-width: 100%;
        height: auto;
        max-height: 100%;
        padding: 1 2;
        border: thick $background 80%;
        background: $surface;
    }
    #link-target { max-height: 4; overflow: hidden; }
    #link-actions Button { width: 100%; margin-top: 1; }
    """
    BINDINGS: ClassVar = [Binding("escape,space", "close", "Cancel")]

    def __init__(self, url: str, *, can_replace: bool) -> None:
        super().__init__()
        self.url = url
        self.can_replace = can_replace

    def compose(self) -> ComposeResult:
        with Vertical(id="link-actions"):
            yield Static(self.url, id="link-target", markup=False)
            yield Button("Open in Kiosque", id="preview", variant="primary")
            yield Button("Open in browser", id="browser")
            if self.can_replace:
                yield Button("Replace this post in reading list", id="replace")
            yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        match event.button.id:
            case "preview":
                self.dismiss("preview")
            case "browser":
                self.dismiss("browser")
            case "replace":
                self.dismiss("replace")
            case _:
                self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)
