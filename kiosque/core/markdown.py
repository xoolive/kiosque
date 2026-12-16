"""Markdown fragments generated from social API data."""

import re
from urllib.parse import quote, urlsplit


def web_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not any(char.isspace() or ord(char) < 32 for char in url)
            and "\\" not in url
            and (parsed.port is None or parsed.port > 0)
        )
    except ValueError:
        return False


def markdown_link(label: str, url: str, *, image: bool = False) -> str:
    if not web_url(url):
        return ""
    label = re.sub(r"([\\\[\]`_*])", r"\\\1", " ".join(label.splitlines()))
    destination = quote(url, safe=":/?#[]@!$&'()*+,;=%")
    return f"{'!' if image else ''}[{label}](<{destination}>)"
