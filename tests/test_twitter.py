from unittest.mock import MagicMock

from kiosque.website import twitter


def test_preview_includes_link_from_later_self_reply(monkeypatch):
    url = "https://x.com/ea4gpz/status/101"
    article_url = (
        "https://destevez.net/2026/10/a-high-sensitivity-ads-b-receiver/"
    )

    def tweet(post_id, text, *, author="ea4gpz", parent=None, replies=0):
        return {
            "id": post_id,
            "text": text,
            "author": {"screen_name": author, "name": author},
            "replying_to_status": parent,
            "replying_to": "ea4gpz" if parent else None,
            "replies": replies,
        }

    tweets = {
        "101": tweet("101", "New blog post", replies=3),
        "102": tweet("102", "More details", parent="101"),
        "103": tweet("103", f"Read more: {article_url}", parent="102"),
        "104": tweet(
            "104", "Another user's reply", author="other", parent="101"
        ),
        "105": tweet("105", "Author replying to another user", parent="104"),
    }
    fetch = MagicMock(side_effect=lambda url: tweets[url.rsplit("/", 1)[-1]])
    get = MagicMock()
    get.return_value.content = b"""
      <article><a href="/ea4gpz/status/101">Original</a></article>
      <article><a href="/EA4GPZ/status/103">Link</a></article>
      <article><a href="/ea4gpz/status/102">More</a></article>
      <article><a href="/other/status/104">Other</a></article>
      <article><a href="/ea4gpz/status/105">Reply to other</a></article>
    """
    monkeypatch.setattr(twitter, "_fetch", fetch)
    monkeypatch.setattr(twitter, "get_with_retry", get)
    assert twitter.Twitter().content(url).split("\n\n---\n\n") == [
        "New blog post",
        "More details",
        f"Read more: {article_url}",
    ]
    get.assert_called_once_with(url, timeout=5.0)
    assert "https://x.com/ea4gpz/status/104" not in {
        call.args[0] for call in fetch.call_args_list
    }


def test_preview_keeps_known_posts_if_x_does_not_expose_conversation(
    monkeypatch,
):
    original = {"id": "101", "author": {"screen_name": "ea4gpz"}, "replies": 1}
    get = MagicMock(side_effect=RuntimeError("page unavailable"))
    monkeypatch.setattr(twitter, "get_with_retry", get)
    assert twitter._with_visible_replies([original]) == [original]
