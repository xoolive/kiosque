from unittest.mock import call

from kiosque.website import bluesky

_AUTHOR = "did:plc:author"
_OTHER = "did:plc:other"


def _post(number, *, did=_AUTHOR, handle="author.bsky.social", replies=0):
    return {
        "post": {
            "uri": f"at://{did}/app.bsky.feed.post/{number}",
            "author": {"did": did, "handle": handle},
            "replyCount": replies,
            "record": {
                "text": f"Post {number}",
                "createdAt": f"2026-01-{number:02}T00:00:00Z",
            },
        }
    }


def test_preview_from_middle_reads_only_author_thread(monkeypatch):
    root = _post(2, replies=3) | {"parent": _post(1, did=_OTHER)}
    middle = _post(3, handle="new-handle.bsky.social")
    other = _post(7, did=_OTHER, replies=1) | {"replies": [_post(8)]}
    tail = _post(4, replies=1)
    thread_by_uri = {
        "at://new-handle.bsky.social/app.bsky.feed.post/3": middle
        | {"parent": root, "replies": [tail]},
        # The reply view skips the bookmarked post, which we already know
        # descends from the root, and returns side branches out of order.
        root["post"]["uri"]: root
        | {"replies": [_post(9), other, {"blocked": True}, _post(6)]},
        tail["post"]["uri"]: tail | {"replies": [_post(5)]},
    }
    requests = []

    def get_thread(uri, *, parent_height=0):
        requests.append(call(uri, parent_height))
        return thread_by_uri[uri]

    monkeypatch.setattr(bluesky, "_get_thread", get_thread)
    bluesky._fetch.cache_clear()
    site = bluesky.Bluesky()
    result = site.full_text(
        "https://bsky.app/profile/new-handle.bsky.social/post/3"
    )
    assert "title: Bluesky thread by @new-handle.bsky.social" in result
    assert "date: 2026-01-02" in result
    assert result.split("---\n", 2)[2].strip().split("\n\n---\n\n") == [
        "Post 2",
        "Post 3",
        "Post 4",
        "Post 5",
        "Post 6",
        "Post 9",
    ]
    assert requests == [
        call("at://new-handle.bsky.social/app.bsky.feed.post/3", 1000),
        call(root["post"]["uri"], 0),
        call(tail["post"]["uri"], 0),
    ]


def test_render_external_links_uses_utf8_offsets_and_avoids_duplicate_card():
    start = len("🐈 ".encode())
    url = "https://example.org/article"
    post = {
        "record": {
            "text": "🐈 article… : suite",
            "facets": [
                {
                    "index": {
                        "byteStart": start,
                        "byteEnd": start + len("article…".encode()),
                    },
                    "features": [
                        {"$type": "app.bsky.richtext.facet#link", "uri": url}
                    ],
                }
            ],
        },
        "embed": {"external": {"title": "Read more", "uri": url}},
    }
    assert bluesky._render_post(post) == f"🐈 [article…](<{url}>) : suite"
    post["record"]["facets"] = []
    assert bluesky._render_post(post).endswith(f"[Read more](<{url}>)")
