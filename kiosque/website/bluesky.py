from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, ClassVar
from urllib.parse import urlsplit

from ..core.client import get_with_retry
from ..core.markdown import markdown_link
from ..core.website import Website

_REPLY_DEPTH = 4
_MAX_PARENT_HEIGHT = 1000


@dataclass(frozen=True)
class _Preview:
    handle: str
    date: str | None
    posts: tuple[str, ...]


def _get_thread(uri: str, *, parent_height: int = 0) -> dict[str, Any]:
    response = get_with_retry(
        "https://public.api.bsky.app/xrpc/app.bsky.feed.getPostThread",
        params={
            "uri": uri,
            "depth": _REPLY_DEPTH,
            "parentHeight": parent_height,
        },
    )
    response.raise_for_status()
    return response.json()["thread"]


def _is_by(node: dict[str, Any], did: str) -> bool:
    return node.get("post", {}).get("author", {}).get("did") == did


def _render_text(record: dict[str, Any]) -> tuple[str, set[str]]:
    text = record.get("text", "").encode("utf-8")
    parts: list[str] = []
    linked: set[str] = set()
    offset = 0
    for facet in sorted(
        record.get("facets", []), key=lambda item: item["index"]["byteStart"]
    ):
        start = facet["index"]["byteStart"]
        end = facet["index"]["byteEnd"]
        if not (offset <= start < end <= len(text)):
            continue
        for feature in facet.get("features", []):
            if feature.get("$type") != "app.bsky.richtext.facet#link":
                continue
            uri = feature["uri"]
            try:
                before = text[offset:start].decode()
                label = text[start:end].decode()
            except UnicodeDecodeError:
                break
            if link := markdown_link(label, uri):
                parts.extend([before, link])
                linked.add(uri)
                offset = end
                break
    return "".join([*parts, text[offset:].decode()]).strip(), linked


def _render_post(post: dict[str, Any]) -> str:
    text, linked = _render_text(post["record"])
    parts = [text]
    embed = post.get("embed") or {}
    if embed.get("$type") == "app.bsky.embed.recordWithMedia#view":
        embed = embed.get("media") or {}
    if external := embed.get("external"):
        uri = external.get("uri", "")
        if uri not in linked:
            parts.append(markdown_link(external.get("title") or uri, uri))
    for image in embed.get("images", []):
        parts.append(
            markdown_link(
                image.get("alt") or "Photo",
                image.get("fullsize") or image.get("thumb") or "",
                image=True,
            )
        )
    return "\n\n".join(filter(None, parts)) or "*This post has no text.*"


@lru_cache(maxsize=128)
def _fetch(url: str) -> _Preview:
    parsed = urlsplit(url)
    match = re.fullmatch(r"/profile/([^/]+)/post/([^/]+)/?", parsed.path)
    if parsed.hostname != "bsky.app" or match is None:
        raise ValueError("Expected a Bluesky post URL.")
    actor, post_id = match.groups()
    current = _get_thread(
        f"at://{actor}/app.bsky.feed.post/{post_id}",
        parent_height=_MAX_PARENT_HEIGHT,
    )
    if "post" not in current:
        raise ValueError("This Bluesky post is unavailable.")
    author = current["post"]["author"]
    did = author["did"]

    # Keep the known path to the bookmarked post in case the reply view
    # does not list it. Stop at a different author or an unavailable parent.
    known_children: dict[str, dict[str, Any]] = {}
    parent = current.get("parent")
    while parent and _is_by(parent, did):
        known_children[parent["post"]["uri"]] = current
        current = parent
        parent = current.get("parent")

    created = current["post"]["record"].get("createdAt")
    pending = [current]
    seen: set[str] = set()
    posts: list[str] = []
    while pending:
        node = pending.pop()
        post = node["post"]
        uri = post["uri"]
        if uri in seen:
            continue
        seen.add(uri)
        posts.append(_render_post(post))

        replies = node.get("replies") or []
        if not replies and post.get("replyCount", 0) > 0:
            # Parent views and depth-limited replies may omit their children.
            replies = _get_thread(uri).get("replies") or []
        children = {
            child["post"]["uri"]: child
            for child in replies
            if _is_by(child, did)
        }
        if known := known_children.get(uri):
            children.setdefault(known["post"]["uri"], known)
        pending.extend(
            sorted(
                children.values(),
                key=lambda child: child["post"]["record"].get("createdAt", ""),
                reverse=True,
            )
        )
    return _Preview(
        author["handle"], created[:10] if created else None, tuple(posts)
    )


class Bluesky(Website):
    base_url = "https://bsky.app/"
    alias: ClassVar[list[str]] = ["bluesky"]
    header_entries: ClassVar[list[str]] = ["title", "date", "url"]

    def title(self, url: str) -> str:
        preview = _fetch(url)
        kind = "thread" if len(preview.posts) > 1 else "post"
        return f"Bluesky {kind} by @{preview.handle}"

    def date(self, url: str) -> str | None:
        return _fetch(url).date

    def content(self, url: str) -> str:
        return "\n\n---\n\n".join(_fetch(url).posts)
