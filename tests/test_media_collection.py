from kiosque.core.media_collection import (
    CollectionVideo,
    is_france_tv_collection,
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
