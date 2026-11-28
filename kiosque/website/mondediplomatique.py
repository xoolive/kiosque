from functools import lru_cache
from typing import ClassVar
from urllib.parse import unquote, urljoin

from bs4 import BeautifulSoup

from ..core.client import client
from ..core.website import Website


class MondeDiplomatique(Website):
    base_url = "https://www.monde-diplomatique.fr/"
    # login_url = "https://lecteurs.mondediplo.net/?page=connexion_sso"
    login_url = "https://www.monde-diplomatique.fr/load_mon_compte"
    alias: ClassVar = ["diplomatique", "diplo"]

    description_meta: ClassVar = {"name": ["description"]}

    article_node = ("div", {"class": "texte"})

    clean_nodes: ClassVar = ["figure", "div", "small", "a"]
    clean_attributes: ClassVar = ["h3", "span"]

    @property
    def login_dict(self):
        credentials = self.credentials
        assert credentials is not None

        c = client.get(self.base_url)
        c.raise_for_status()

        c = client.post(
            "https://www.monde-diplomatique.fr/mon_compte?var_zajax=contenu",
            json=dict(
                retour="https://www.monde-diplomatique.fr/",
                erreur_connexion="",
                triggerAjaxLoad="",
            ),
        )
        c.raise_for_status()

        e = BeautifulSoup(c.content, features="lxml")
        formulaire_action = e.find(
            "input", attrs={"name": "formulaire_action"}
        ).attrs["value"]
        formulaire_action_args = e.find(
            "input", attrs={"name": "formulaire_action_args"}
        ).attrs["value"]
        retour = e.find(
            "input", attrs={"name": "formulaire_action_sign"}
        ).attrs["value"]
        _jeton = e.find("input", attrs={"name": "_jeton"}).attrs["value"]

        return {
            "formulaire_action": formulaire_action,
            "formulaire_action_args": formulaire_action_args,
            "retour": retour,
            "_jeton": _jeton,
            "valider": "Valider",
            "email": credentials["username"],
            "mot_de_passe": credentials["password"],
            "email_nobot": "",
        }

    @lru_cache()
    def latest_issue_url(self):
        c = client.get(self.base_url)
        c.raise_for_status()

        e = BeautifulSoup(c.content, features="lxml")

        current = e.select_one(".menu-dernier-numero a[href], a#entree-numero")
        if current is None:
            raise ValueError(
                "Could not find the latest Monde diplomatique issue"
            )
        issue_url = urljoin(self.base_url, str(current["href"]))

        c = client.get(issue_url)
        c.raise_for_status()
        e = BeautifulSoup(c.content, features="lxml")

        # The redesigned issue page links to a separate format chooser.
        download = e.select_one('a[href^="/telechargement/"]')
        if download is not None:
            download_url = urljoin(issue_url, str(download["href"]))
            c = client.get(download_url)
            c.raise_for_status()
            e = BeautifulSoup(c.content, features="lxml")
        else:
            download_url = issue_url

        pdf = e.select_one(
            'div.format.pdf a[href*="/action/telecharger_ebook/"]'
        )
        if pdf is None:
            raise ValueError(
                "Could not find the Monde diplomatique PDF download"
            )
        return urljoin(download_url, str(pdf["href"]))

    def file_name(self, c) -> str:
        return unquote(
            c.headers["Content-Disposition"]
            .split(";")[1]
            .split("=")[1]
            .strip('"')
        )
