import time
from unittest.mock import patch

import httpx
import pytest

from kiosque.website._courrier_session import read_session, write_session
from kiosque.website.courrierinternational import (
    PDF_HOST,
    CourrierInternational,
)


@pytest.mark.parametrize(
    ("method", "status", "error", "message"),
    [
        ("POST", 403, ValueError, "Télécharger le PDF"),
        ("GET", 403, httpx.HTTPStatusError, "403"),
        ("POST", 406, httpx.HTTPStatusError, "406"),
        ("POST", 302, ValueError, "did not issue a subscriber session"),
        ("POST", 200, ValueError, "did not issue a subscriber session"),
    ],
)
def test_login_rejection(method, status, error, message):
    site = CourrierInternational()
    site.credentials = {"username": "reader@example.test", "password": "test"}
    site.connected = False

    def publisher(request):
        assert str(request.url) == site.login_url
        return httpx.Response(status if request.method == method else 200)

    with (
        httpx.Client(transport=httpx.MockTransport(publisher)) as shared,
        patch("kiosque.core.client.client", shared),
        pytest.raises(error, match=message),
    ):
        site.resolve_latest_issue()
    assert not site.connected


@pytest.mark.parametrize(
    ("slug", "archive_issue", "filename"),
    [
        ("1883", "1883", "h1883.pdf"),
        ("1885-86-87", "1885", "h1885-1886-1887.pdf"),
        ("1885-1886", "1885", "h1885-1886.pdf"),
        ("1899-00-01", "1899", "h1899-1900-1901.pdf"),
    ],
)
@pytest.mark.parametrize("privacy", [None, "exempt"])
def test_uses_login_response_cookies_for_pdf(
    tmp_path, monkeypatch, privacy, slug, archive_issue, filename
):
    site = CourrierInternational()
    site.credentials = {"username": "reader@example.test", "password": "test"}
    if privacy:
        site.credentials["pa_privacy"] = privacy
    monkeypatch.setattr(CourrierInternational, "connected", False)
    body_reads = []
    requests = []

    class PDFBody(httpx.SyncByteStream):
        def __iter__(self):
            body_reads.append(True)
            yield b"%PDF-1.4\n%%EOF"

    cover = (
        '<section class="hebdo-section">'
        f'<a href="/magazine/2026/{slug}-magazine">'
    )
    pdf_url = f"https://{PDF_HOST}/archives/h{archive_issue}"

    def publisher(request):
        requests.append((request.method, str(request.url)))
        if str(request.url) == site.login_url:
            if request.method == "GET":
                assert "cookie" not in request.headers
                return httpx.Response(
                    200, headers={"Set-Cookie": "user_session=form; Path=/"}
                )
            assert request.method == "POST"
            expected = {"user_session=form"}
            if privacy:
                expected.add("pa_privacy=%22exempt%22")
            assert set(request.headers["cookie"].split("; ")) == expected
            assert (
                request.headers["origin"]
                == "https://secure.courrierinternational.com"
            )
            return httpx.Response(
                302,
                headers={
                    "Location": site.base_url,
                    "Set-Cookie": (
                        "lmd_a_s=test; Domain=courrierinternational.com; "
                        "Path=/; Secure; HttpOnly"
                    ),
                },
            )
        if str(request.url) == site.base_url:
            return httpx.Response(200, text=cover)
        assert str(request.url) == pdf_url
        assert request.headers["cookie"] == "lmd_a_s=test"
        return httpx.Response(
            200, headers={"Content-Type": "application/pdf"}, stream=PDFBody()
        )

    with (
        httpx.Client(transport=httpx.MockTransport(publisher)) as shared,
        patch("kiosque.core.client.client", shared),
        patch("kiosque.website.courrierinternational.client", shared),
    ):
        assert site.resolve_latest_issue() == filename
        assert not body_reads
        monkeypatch.chdir(tmp_path)
        site.save_latest_issue()

    assert (tmp_path / filename).read_bytes() == b"%PDF-1.4\n%%EOF"
    assert body_reads == [True]
    assert requests == [
        ("GET", site.login_url),
        ("POST", site.login_url),
        ("GET", site.base_url),
        ("GET", pdf_url),
        ("GET", pdf_url),
    ]


def test_renew_rejected_pdf_session_once(tmp_path, monkeypatch):
    path = tmp_path / "private" / "account.json"
    expires = time.time() + 300
    write_session(path, {"lmd_a_s": "old"}, expires)
    site = CourrierInternational()
    site.credentials = {"username": "reader", "pdf_login": "firefox"}
    url = f"https://{PDF_HOST}/archives/h1885"
    filename = "h1885-1886-1887.pdf"
    calls = []

    def publisher(request):
        if str(request.url) == site.base_url:
            return httpx.Response(
                200,
                text=(
                    '<section class="hebdo-section">'
                    '<a href="/magazine/2026/1885-86-87-magazine">'
                ),
            )
        assert str(request.url) == url
        calls.append(request.headers["Cookie"])
        if calls[-1] == "lmd_a_s=old":
            return httpx.Response(403)
        return httpx.Response(
            200,
            headers={"Content-Type": "application/pdf"},
            content=b"%PDF-test",
        )

    module = "kiosque.website.courrierinternational"
    with (
        patch(module + ".cache_path", return_value=path),
        patch(
            module + ".sign_in", return_value=({"lmd_a_s": "new"}, expires)
        ) as login,
        httpx.Client(transport=httpx.MockTransport(publisher)) as client,
        patch(module + ".client", client),
    ):
        assert site.resolve_latest_issue() == filename
        monkeypatch.chdir(tmp_path)
        site.save_latest_issue()
        login.assert_called_once()
    assert (tmp_path / filename).read_bytes() == b"%PDF-test"
    assert calls == ["lmd_a_s=old", "lmd_a_s=new", "lmd_a_s=new"]
    assert read_session(path) == {"lmd_a_s": "new"}
    assert not path.stat().st_mode & 0o077
    write_session(path, {"lmd_a_s": "expired"}, time.time() - 1)
    assert read_session(path) == {}
