from __future__ import annotations

import re
from functools import lru_cache
from typing import ClassVar
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from ..core.client import client, get_with_retry, post_with_retry
from ..core.website import Website
from ._courrier_session import (
    PDF_HOST,
    cache_path,
    read_session,
    sign_in,
    write_session,
)


class CourrierInternational(Website):
    """Courrier International scraper.

    Note: Login is geo-blocked and returns 406 Not Acceptable for requests
    from outside France/Europe. To access from other regions, configure a
    SOCKS/HTTP proxy with a French/EU IP address in kiosque.conf:

    [proxy]
    url = socks5://localhost:1080

    See TROUBLESHOOTING.md for proxy setup instructions.

    Login and PDF downloads share the configured HTTP client, including its
    proxy and the cookies returned by the publisher at sign-in.
    """

    base_url = "https://www.courrierinternational.com/"
    login_url = "https://secure.courrierinternational.com/sfuser/connexion"

    alias: ClassVar = ["courrier"]

    article_node = ("div", {"class": "article-text"})

    clean_attributes: ClassVar = ["h3"]
    clean_nodes: ClassVar = [
        "div",
        ("span", {"class": "empty-author-name-short"}),
    ]

    header_entries: ClassVar = [
        "title",
        "author",
        "date",
        "url",
        "original_url",
        "description",
    ]

    @property
    def login_dict(self):
        credentials = self.credentials
        assert credentials is not None

        return {
            "email": credentials["username"],
            "password": credentials["password"],
            "submit-button": "Je me connecte",
        }

    def login(self) -> httpx.Response | None:
        if self.connected or self.credentials is None:
            return None

        # Open the login form first so the shared client retains user_session.
        form = get_with_retry(self.login_url)
        form.raise_for_status()
        # Optional Piano Analytics privacy preference, not an auth token.
        if self.credentials.get("pa_privacy") == "exempt":
            client.cookies.set(
                "pa_privacy",
                "%22exempt%22",
                domain="secure.courrierinternational.com",
            )
        response = post_with_retry(
            self.login_url,
            data=self.login_dict,
            headers={
                "Origin": "https://secure.courrierinternational.com",
                "Referer": self.login_url,
            },
            follow_redirects=False,
        )
        if response.status_code == 403:
            raise ValueError(
                "Courrier international refused Kiosque's sign-in (HTTP 403). "
                "Sign in to your subscriber account in your browser and choose "
                "'Télécharger le PDF' from the issue page: "
                "https://www.courrierinternational.com/magazine"
            )
        if not response.is_redirect:
            response.raise_for_status()
        # A redirect is normal after a successful sign-in. Only treat it as
        # success if this response actually issued an authenticated session.
        if "lmd_a_s" not in response.cookies:
            raise ValueError(
                "Courrier international did not issue a subscriber session."
            )
        self.connected = True
        return response

    @lru_cache()
    def _latest_issue_slug(self) -> str:
        response = client.get(self.base_url)
        response.raise_for_status()
        page = BeautifulSoup(response.content, features="lxml")
        cover = page.select_one("section.hebdo-section a[href]")
        href = cover.get("href") if cover else None
        if not isinstance(href, str):
            raise ValueError(
                "Courrier international: latest issue cover not found."
            )

        edition = urlsplit(urljoin(self.base_url, href))
        issue = re.fullmatch(
            r"/magazine/[0-9]{4}/([0-9]+(?:-[0-9]+)*)-magazine", edition.path
        )
        if (
            edition.scheme != "https"
            or edition.netloc != "www.courrierinternational.com"
            or not issue
        ):
            raise ValueError(
                "Courrier international: unexpected weekly issue URL."
            )
        return issue[1]

    def latest_issue_url(self) -> str:
        # The publisher indexes a combined PDF by its first issue number.
        first = self._latest_issue_slug().split("-", 1)[0]
        return f"https://{PDF_HOST}/archives/h{first}"

    @staticmethod
    def _check_pdf_response(response: httpx.Response) -> None:
        response.raise_for_status()
        content_type = response.headers.get("content-type", "").split(";", 1)[0]
        if content_type.strip().lower() != "application/pdf":
            raise ValueError("Courrier international did not return a PDF.")

    @property
    def _firefox_pdf(self) -> bool:
        return (self.credentials or {}).get("pdf_login") == "firefox"

    def _subscriber_pdf(self, *, download: bool) -> httpx.Response:
        assert self.credentials is not None
        path = cache_path(self.credentials["username"])
        url = self.latest_issue_url()
        cookies = read_session(path)
        while True:
            cached = bool(cookies)
            if not cached:
                cookies, expiry = sign_in(self.credentials)
            # Never forward session tokens through redirects or a shared jar.
            header = "; ".join(
                f"{key}={value}" for key, value in cookies.items()
            )
            with client.stream(
                "GET", url, headers={"Cookie": header}, follow_redirects=False
            ) as response:
                if cached and (
                    response.status_code in {401, 402, 403}
                    or response.is_redirect
                ):
                    path.unlink(missing_ok=True)
                    cookies = {}
                    continue
                self._check_pdf_response(response)
                if download and not response.read().startswith(b"%PDF-"):
                    raise ValueError(
                        "Courrier international returned an invalid PDF."
                    )
                if not cached:
                    write_session(path, cookies, expiry)
                return response

    def file_name(self, c: httpx.Response) -> str:
        first, *suffixes = self._latest_issue_slug().split("-")
        numbers = [first]
        previous = int(first)
        for suffix in suffixes:
            number = int(suffix)
            if len(suffix) < len(str(previous)):
                # Expand abbreviated numbers, including a rollover (1899-00).
                scale = 10 ** len(suffix)
                number = previous + (number - previous) % scale
            numbers.append(str(number))
            previous = number
        return "h" + "-".join(numbers) + ".pdf"

    def resolve_latest_issue(self) -> str:
        if self._firefox_pdf:
            response = self._subscriber_pdf(download=False)
        else:
            if not self.connected:
                self.login()
            with client.stream("GET", self.latest_issue_url()) as response:
                self._check_pdf_response(response)
        return self.file_name(response)

    def get_latest_issue(self) -> httpx.Response:
        if self._firefox_pdf:
            return self._subscriber_pdf(download=True)
        response = super().get_latest_issue()
        self._check_pdf_response(response)
        if not response.content.startswith(b"%PDF-"):
            raise ValueError("Courrier international returned an invalid PDF.")
        return response

    def author(self, url: str):
        author = super().author(url)
        if author is not None:
            return author

        e = self.bs4(url)

        author_node = e.find("div", {"class", "author-name-short"})
        if author_node is not None:
            return author_node.text

        author_node = e.find("p", {"class": "author-name"})
        if author_node is not None:
            return author_node.text

        return ""

    def original_url(self, url: str) -> str | None:
        e = self.bs4(url)
        div = e.find("div", {"class", "article-url-origin"})
        if div is None:
            return None
        link = div.find("a")
        if link is None:
            return None
        return link.attrs["href"]
