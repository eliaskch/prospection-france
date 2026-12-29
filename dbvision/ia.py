"""L'IA du CRM : le moteur choisi dans Sellbird (Antigravity chez Elias), jamais un autre.

Deux façons seulement : comprendre un texte, sans aucun outil, ou chercher sur le web.
La recherche ne donne que des pistes : auto.py rouvre lui-même chaque site avant de garder
quoi que ce soit.
"""

from __future__ import annotations

import json
import re


class Stopped(Exception):
    """L'IA ne peut pas continuer (non connectée, limite atteinte)."""


def read_json(text: str) -> dict:
    found = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(found[0], strict=False) if found else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _why(kind: str) -> str:
    return {"auth": "Antigravity n'est plus connecté au serveur.", "setup": "Antigravity n'est pas prêt sur le serveur.",
            "isolation": "Antigravity ne peut pas être isolé sur ce serveur, rien n'a été envoyé.",
            "usage_limit": "La limite de ton abonnement Google est atteinte. Réessaie plus tard."}.get(kind, "")


async def understand(prompt: str, task: str, seconds: int = 60) -> dict:
    """Une réponse JSON, sans web ni outil. {} si l'IA ne répond pas."""
    from sellbird.dashboard import _offer_brain
    brain, _, _ = await _offer_brain()
    return read_json(await brain.think(prompt, expect_json=True, timeout=seconds, max_retries=1, agent="dbvision", task=task))


async def search(prompt: str, seconds: int = 420) -> dict:
    """Une réponse JSON après recherche sur le web. {} pour un échec passager."""
    from sellbird.antigravity import AntigravityClient, AntigravityError
    from sellbird.config import load_config
    brain = load_config().brain
    if brain.provider != "antigravity":
        raise Stopped("La recherche automatique a besoin d'Antigravity comme moteur.")
    try:
        return read_json((await AntigravityClient(brain.model).run(prompt, seconds, search=True)).text)
    except AntigravityError as e:
        if why := _why(e.kind):
            raise Stopped(why) from None
        return {}
