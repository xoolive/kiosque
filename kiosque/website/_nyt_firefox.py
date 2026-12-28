"""Read an explicitly configured Firefox session for NYT requests only."""

import platform
import re
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from bs4 import BeautifulSoup

from ..core.client import proxy_url


def _rows(database: Path) -> list[tuple[str, str, str, int]]:
    with closing(
        sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.1)
    ) as conn:
        return conn.execute(
            """SELECT name, value, path, expiry FROM moz_cookies
               WHERE host IN (
                   '.nytimes.com', 'www.nytimes.com', '.www.nytimes.com'
               )
                 AND originAttributes = ''
               ORDER BY length(path) DESC, creationTime"""
        ).fetchall()


def _profile_cookies(database: Path) -> list[tuple[str, str, str, int]]:
    try:
        return _rows(database)
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode not in {
            sqlite3.SQLITE_BUSY,
            sqlite3.SQLITE_LOCKED,
        }:
            raise

    # Some Firefox versions lock the live store. SQLite can read a private
    # snapshot as long as it includes the WAL from the same generation.
    wal = database.with_name(database.name + "-wal")
    files = (database, wal)

    def stamps() -> list[tuple[int, int, int] | None]:
        result = []
        for path in files:
            try:
                info = path.stat()
            except FileNotFoundError:
                result.append(None)
            else:
                result.append((info.st_ino, info.st_size, info.st_mtime_ns))
        return result

    with TemporaryDirectory(prefix="kiosque-nyt-") as temp:
        directory = Path(temp)
        for _ in range(3):
            before = stamps()
            for path in files:
                copy = directory / path.name
                try:
                    shutil.copyfile(path, copy)
                except FileNotFoundError:
                    copy.unlink(missing_ok=True)
            if before == stamps() and before[0] is not None:
                return _rows(directory / database.name)
    raise ValueError(
        "Firefox updated its cookie store during the read; try again."
    )


def _cookie_header(database: Path, path: str) -> str:
    now = time.time()
    session = []
    for name, value, scope, expiry in _profile_cookies(database):
        # Firefox stores expiry in milliseconds in recent profiles.
        expires_at = expiry / 1000 if expiry > 10**11 else expiry
        if expires_at <= now or not (
            path == scope or path.startswith(scope.rstrip("/") + "/")
        ):
            continue
        if not re.fullmatch(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+", name):
            continue
        if not re.fullmatch(
            r"[\x21\x23-\x2b\x2d-\x3a\x3c-\x5b\x5d-\x7e]*", value
        ):
            continue
        session.append((name, value))
    if not any(name == "NYT-S" and value for name, value in session):
        raise ValueError(
            "Sign in to the NYT in the configured Firefox profile first."
        )
    return "; ".join(f"{name}={value}" for name, value in session)


def _headers(profile: Path, language: str) -> dict[str, str]:
    compatibility = (profile / "compatibility.ini").read_text(encoding="utf-8")
    version = re.search(r"^LastVersion=(\d+)\.", compatibility, re.MULTILINE)
    if version is None:
        raise ValueError(
            "Cannot determine the version of the configured Firefox profile."
        )
    system = {
        "Darwin": "Macintosh; Intel Mac OS X 10.15",
        "Windows": "Windows NT 10.0; Win64; x64",
    }.get(platform.system(), f"X11; Linux {platform.machine()}")
    major = version[1]
    return {
        "User-Agent": (
            f"Mozilla/5.0 ({system}; rv:{major}.0) "
            f"Gecko/20100101 Firefox/{major}.0"
        ),
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
        ),
        "Accept-Language": language,
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Priority": "u=0, i",
        "TE": "trailers",
    }


def fetch_article(url: str, profile_path: str, language: str) -> BeautifulSoup:
    target = httpx.URL(url)
    if (
        target.scheme != "https"
        or target.host != "www.nytimes.com"
        or target.port is not None
        or target.userinfo
    ):
        raise ValueError(
            "Firefox session requests are limited to https://www.nytimes.com/."
        )
    profile = Path(profile_path).expanduser().resolve()
    try:
        headers = _headers(profile, language)
        # raw_path includes the query, whereas cookie scope uses only the path.
        path = target.raw_path.split(b"?", 1)[0].decode("ascii")
        headers["Cookie"] = _cookie_header(profile / "cookies.sqlite", path)
    except (OSError, sqlite3.Error) as exc:
        raise ValueError(
            "Cannot read the configured Firefox profile for the NYT."
        ) from exc

    # Isolate the browser session from Kiosque's shared cookie jar and do not
    # send explicit Cookie headers to redirected URLs.
    transport = None
    proxy = proxy_url
    if proxy and proxy.startswith("socks"):
        from httpx_socks import SyncProxyTransport

        transport = SyncProxyTransport.from_url(proxy)
        proxy = None
    with httpx.Client(proxy=proxy, transport=transport, timeout=30) as session:
        response = session.get(target, headers=headers, follow_redirects=False)
        response.raise_for_status()
    return BeautifulSoup(response.content, "lxml")
