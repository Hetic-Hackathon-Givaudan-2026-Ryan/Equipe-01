"""Accès réseau poli et conforme : robots.txt, pause entre requêtes, encodage correct.

Deux règles :
- Les PAGES WEB et FLUX RSS (exploration) ne sont lus que si leur robots.txt l'autorise.
  En cas de doute (robots.txt refusé ou injoignable), on s'abstient.
- Les API OFFICIELLES (BODACC, GDELT, France Travail, API Recherche d'Entreprises)
  sont conçues pour un usage programmatique : leurs conditions d'utilisation
  s'appliquent, le robots.txt (destiné aux robots d'exploration) ne les concerne pas.
"""

import time
from urllib import robotparser
from urllib.parse import urlparse

import requests

from veille.config import PAUSE_SECONDES, TIMEOUT, USER_AGENT

session = requests.Session()
session.headers.update({"User-Agent": USER_AGENT})

_robots: dict[str, robotparser.RobotFileParser] = {}
_dernier_appel: dict[str, float] = {}

# Délai minimal propre à certains services (leurs conditions d'usage).
# GDELT : « Please limit requests to one every 5 seconds ».
PAUSE_PAR_HOTE = {"api.gdeltproject.org": 6.0}
ESSAIS = 3
# GDELT refuse souvent les premières requêtes : deux nouveaux essais (15 s puis 30 s), puis abandon
ESSAIS_PAR_HOTE = {"api.gdeltproject.org": 2}
ATTENTE_PAR_HOTE = {"api.gdeltproject.org": 15.0}
ATTENTE_MAX = 120.0


def _patienter(hote: str) -> None:
    pause = PAUSE_PAR_HOTE.get(hote, PAUSE_SECONDES)
    attente = pause - (time.monotonic() - _dernier_appel.get(hote, 0))
    if attente > 0:
        time.sleep(attente)
    _dernier_appel[hote] = time.monotonic()


def autorise_par_robots(url: str) -> bool:
    parties = urlparse(url)
    base = f"{parties.scheme}://{parties.netloc}"
    if base not in _robots:
        regles = robotparser.RobotFileParser()
        try:
            r = session.get(base + "/robots.txt", timeout=10)
            if r.status_code == 200:
                regles.parse(r.text.splitlines())
            elif r.status_code == 404:
                regles.allow_all = True
            else:
                regles.disallow_all = True
        except requests.RequestException:
            regles.disallow_all = True
        _robots[base] = regles
    return _robots[base].can_fetch(USER_AGENT, url)


def get_api(url: str, **kwargs) -> requests.Response:
    """Appel à une API officielle (pas de contrôle robots.txt, mais une pause polie).
    En cas de refus temporaire (429, 503) ou de connexion coupée, on réessaie
    en attendant de plus en plus longtemps."""
    hote = urlparse(url).netloc
    kwargs.setdefault("timeout", TIMEOUT)
    attente = ATTENTE_PAR_HOTE.get(hote, 3.0)
    essais = ESSAIS_PAR_HOTE.get(hote, ESSAIS)
    for essai in range(essais + 1):
        _patienter(hote)
        try:
            r = session.get(url, **kwargs)
            if r.status_code not in (429, 503) or essai == essais:
                return r
            delai = min(float(r.headers.get("Retry-After") or attente), ATTENTE_MAX)
        except requests.ConnectionError:
            if essai == essais:
                raise
            delai = attente
        print(f"  [{hote}] refus temporaire, nouvel essai dans {delai:.0f} s…", flush=True)
        time.sleep(delai)
        attente = min(attente * 2, ATTENTE_MAX)
    return r


def get_page(url: str) -> requests.Response | None:
    """Lecture d'une page web ou d'un flux : None si le robots.txt l'interdit."""
    if not autorise_par_robots(url):
        return None
    _patienter(urlparse(url).netloc)
    r = session.get(url, timeout=TIMEOUT)
    if "charset" not in r.headers.get("Content-Type", "").lower():
        r.encoding = r.apparent_encoding or "utf-8"   # évite les « SantÃ© »
    return r
