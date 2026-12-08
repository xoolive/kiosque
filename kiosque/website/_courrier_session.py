"""An isolated Firefox sign-in and a private, account-specific PDF session."""

import hashlib
import json
import os
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from appdirs import user_cache_dir
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright

from ..core.config import validate_proxy_config

HOME = "https://www.courrierinternational.com/"
LOGIN = "https://secure.courrierinternational.com/sfuser/connexion"
PDF_HOST = "macommande.courrierinternational.com"
NAMES = frozenset({"lmd_a_s", "lmd_a_ld", "lmd_a_sp", "lmd_a_m"})


def cache_path(username: str) -> Path:
    account = hashlib.sha256(username.encode()).hexdigest()
    return Path(user_cache_dir("kiosque")) / "courrier" / f"{account}.json"


def read_session(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text())
        if data["expires"] <= time.time():
            return {}
        values = data["cookies"]
        if not isinstance(values, dict) or not values.get("lmd_a_s"):
            return {}
        if not all(
            k in NAMES and isinstance(v, str) for k, v in values.items()
        ):
            return {}
        return values
    except (FileNotFoundError, UnicodeError, ValueError, TypeError, KeyError):
        return {}


def write_session(path: Path, cookies: dict[str, str], expires: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            json.dump({"expires": expires, "cookies": cookies}, out)
            out.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def sign_in(credentials: dict[str, str]) -> tuple[dict[str, str], float]:
    proxy = validate_proxy_config()
    try:
        with sync_playwright() as pw:
            browser = pw.firefox.launch(
                headless=True, proxy={"server": proxy.url} if proxy else None
            )
            try:
                context = browser.new_context()
                page = context.new_page()
                page.set_default_timeout(12000)
                page.goto(HOME, wait_until="load")
                if credentials.get("accept_consent") == "yes":
                    accept = page.get_by_role(
                        "button", name="Accepter et continuer", exact=True
                    ).first
                    if accept.is_visible():
                        accept.click()
                        accept.wait_for(state="hidden")
                        # Let the consent dialog persist the user's choice
                        # before leaving the homepage.
                        page.wait_for_timeout(3000)
                page.goto(LOGIN, wait_until="load")
                form = page.locator('form[name="login"]')
                if page.url != LOGIN or not form.is_visible():
                    raise ValueError(
                        "Courrier subscriber login form unavailable."
                    )
                form.locator('input[name="email"]').fill(
                    credentials["username"]
                )
                form.locator('input[name="password"]').fill(
                    credentials["password"]
                )
                with page.expect_response(
                    lambda r: r.request.method == "POST" and r.url == LOGIN
                ) as pending:
                    form.locator('[type="submit"]').first.click()
                status = pending.value.status
                if status >= 400:
                    raise ValueError(
                        f"Courrier refused Firefox sign-in (HTTP {status})."
                    )
                session = context.cookies([f"https://{PDF_HOST}/archives/"])
            finally:
                browser.close()
    except BrowserError:
        raise ValueError(
            "Firefox sign-in did not finish. Check that Playwright Firefox "
            "is installed (playwright install firefox) and retry."
        ) from None
    cookies = {c["name"]: c["value"] for c in session if c["name"] in NAMES}
    if not cookies.get("lmd_a_s"):
        raise ValueError("Courrier did not issue a subscriber session.")
    expiry = min(
        [time.time() + 30 * 86400]
        + [
            c["expires"]
            for c in session
            if c["name"] in NAMES and c["expires"] > 0
        ]
    )
    return cookies, expiry
