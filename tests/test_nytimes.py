import sqlite3
import time
from contextlib import closing

import httpx
import pytest

from kiosque.website import _nyt_firefox
from kiosque.website.nytimes import NewYorkTimes

URL = "https://www.nytimes.com/2026/12/19/opinion/example.html?smid=test"


@pytest.fixture
def profile(tmp_path):
    (tmp_path / "compatibility.ini").write_text(
        "[Compatibility]\nLastVersion=161.0.1_123\n"
    )
    expiry = int(time.time()) + 3600
    with closing(sqlite3.connect(tmp_path / "cookies.sqlite")) as conn, conn:
        conn.execute("""CREATE TABLE moz_cookies (
            name TEXT, value TEXT, host TEXT, path TEXT, expiry INTEGER,
            originAttributes TEXT, creationTime INTEGER
        )""")
        rows = [
            ("NYT-S", "session", ".nytimes.com", "/", expiry, ""),
            ("scoped", "yes", "www.nytimes.com", "/2026", expiry * 1000, ""),
            ("expired", "no", ".nytimes.com", "/", 1, ""),
            (
                "container",
                "no",
                ".nytimes.com",
                "/",
                expiry,
                "^userContextId=1",
            ),
            ("foreign", "no", "evil.example", "/", expiry, ""),
            ("subdomain", "no", "account.nytimes.com", "/", expiry, ""),
            ("otherpath", "no", ".nytimes.com", "/202", expiry, ""),
        ]
        conn.executemany(
            "INSERT INTO moz_cookies VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(*row, i) for i, row in enumerate(rows)],
        )
    return tmp_path


def test_firefox_session_used_for_article(profile, monkeypatch):
    def respond(request):
        assert str(request.url) == URL
        assert request.headers["Cookie"] == "scoped=yes; NYT-S=session"
        assert request.headers["User-Agent"].endswith("Firefox/161.0")
        return httpx.Response(
            200,
            text='<section name="articleBody"><p>The article.</p></section>',
        )

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(_nyt_firefox.httpx, "Client", lambda **_: client)
    site = NewYorkTimes()
    site.credentials = {"firefox_profile": str(profile)}
    assert site.article(URL).get_text() == "The article."


def test_firefox_session_does_not_follow_redirects(profile, monkeypatch):
    def respond(request):
        assert str(request.url) == URL
        return httpx.Response(302, headers={"Location": "https://example.org/"})

    client = httpx.Client(
        transport=httpx.MockTransport(respond), follow_redirects=True
    )
    monkeypatch.setattr(_nyt_firefox.httpx, "Client", lambda **_: client)
    with pytest.raises(httpx.HTTPStatusError, match="302"):
        _nyt_firefox.fetch_article(URL, str(profile), "en-US")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.nytimes.com.example.org/",
        "http://www.nytimes.com/",
        "https://www.nytimes.com:444/",
    ],
)
def test_firefox_session_rejects_other_origins(url):
    with pytest.raises(ValueError, match="limited to"):
        _nyt_firefox.fetch_article(url, "unused", "en-US")


def test_firefox_requires_logged_in_session(profile):
    with closing(sqlite3.connect(profile / "cookies.sqlite")) as conn, conn:
        conn.execute("DELETE FROM moz_cookies WHERE name = 'NYT-S'")
    with pytest.raises(ValueError, match="Sign in"):
        _nyt_firefox.fetch_article(URL, str(profile), "en-US")
