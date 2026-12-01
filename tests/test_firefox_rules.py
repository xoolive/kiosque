"""The browser uses declarative selectors from existing Python extractors."""

import runpy
import sys
from pathlib import Path

import pytest

EXPORTER = Path(__file__).resolve().parents[1] / "tools/export_firefox_sites.py"


@pytest.mark.parametrize(
    ("module", "hostname", "selector"),
    [
        ("ladepeche", "ladepeche.fr", "div.article-full__body-content"),
        ("rugbyrama", "rugbyrama.fr", "div.article-full__body-content"),
    ],
)
def test_firefox_selector_export(
    module: str, hostname: str, selector: str
) -> None:
    namespace = runpy.run_path(str(EXPORTER))
    rule = namespace["export_site"](module)
    assert rule["hostname"] == hostname
    assert rule["body"] == selector


def test_firefox_generated_rules_are_current(monkeypatch: pytest.MonkeyPatch):
    namespace = runpy.run_path(str(EXPORTER))
    monkeypatch.setattr(sys, "argv", [str(EXPORTER), "--check"])
    namespace["main"]()
