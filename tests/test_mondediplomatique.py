"""Latest issue navigation before and after the November 2026 redesign."""

from unittest.mock import Mock, patch

import pytest

from kiosque.website.mondediplomatique import MondeDiplomatique

BASE = "https://www.monde-diplomatique.fr/"
PDF = "/action/telecharger_ebook/example/issue.pdf"


def response(html):
    return Mock(content=html.encode())


@pytest.mark.parametrize("absolute", [False, True])
def test_redesigned_latest_issue(absolute):
    issue = f"{BASE}2026/12/" if absolute else "/2026/12/"
    responses = [
        response(
            f'<div class="menu-dernier-numero"><a href="{issue}">Lire</a></div>'
        ),
        response(
            '<a href="/telechargement/Le-Monde-diplomatique-2026-12">'
            "Télécharger</a>"
        ),
        response(
            '<div class="format epub EPUB"><a href="/wrong.epub">EPUB</a></div>'
            f'<div class="format pdf PDF"><a href="{PDF}">PDF</a></div>'
        ),
    ]
    with patch(
        "kiosque.website.mondediplomatique.client.get", side_effect=responses
    ) as get:
        assert MondeDiplomatique().latest_issue_url() == BASE + PDF.lstrip("/")
    assert [call.args[0] for call in get.call_args_list] == [
        BASE,
        BASE + "2026/12/",
        BASE + "telechargement/Le-Monde-diplomatique-2026-12",
    ]
    for r in responses:
        r.raise_for_status.assert_called_once_with()


def test_legacy_latest_issue():
    responses = [
        response('<a id="entree-numero" href="2026/11/">Novembre</a>'),
        response(
            '<div class="format pdf PDF"><a class="bouton_telecharger" '
            f'href="{PDF}">PDF</a></div>'
        ),
    ]
    with patch(
        "kiosque.website.mondediplomatique.client.get", side_effect=responses
    ):
        assert MondeDiplomatique().latest_issue_url() == BASE + PDF.lstrip("/")


def test_missing_latest_issue():
    with patch(
        "kiosque.website.mondediplomatique.client.get",
        return_value=response("<html/>"),
    ):
        with pytest.raises(ValueError, match="latest Monde diplomatique issue"):
            MondeDiplomatique().latest_issue_url()


def test_missing_pdf():
    responses = [
        response(
            '<div class="menu-dernier-numero">'
            '<a href="/2026/12/">Lire</a></div>'
        ),
        response('<a href="/telechargement/issue">Télécharger</a>'),
        response(
            '<div class="format pdf PDF">'
            '<a href="/connexion?retour=issue">Connexion requise</a></div>'
        ),
    ]
    with patch(
        "kiosque.website.mondediplomatique.client.get", side_effect=responses
    ):
        with pytest.raises(ValueError, match="PDF download"):
            MondeDiplomatique().latest_issue_url()
