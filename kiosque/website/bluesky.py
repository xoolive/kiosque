from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, ClassVar
from urllib.parse import urlsplit

from ..core.client import get_with_retry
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
        text = post["record"].get("text", "").strip()
        posts.append(text or "*This post has no text.*")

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
