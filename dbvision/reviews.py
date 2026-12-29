"""Demander un avis après un projet livré, et prévenir Elias sur son téléphone.

Le logiciel n'envoie jamais ce message : il le prépare avec les textes d'Elias (tu ou
vous), à ouvrir dans WhatsApp ou l'application mail et à envoyer soi-même. La notification ne
porte aucun nom : c'est un simple signal, le texte est lu ensuite sur le serveur.

``python -m dbvision.reviews`` passe chaque heure de semaine et prévient une fois par
jour au plus, quand une demande arrive à sa date.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from dbvision import store as st
from dbvision.store import Refused, parse_day
from dbvision.work import Work, clean

SITE = "https://" + os.environ.get("DBVISION_DOMAIN", "crm.ek-dev.com")
# Les services de notification des navigateurs. Rien d'autre : le serveur ne doit pas appeler n'importe quelle adresse.
PUSH_HOSTS = ("push.apple.com", "fcm.googleapis.com", "push.services.mozilla.com", "notify.windows.com")
TONES = ("", "tu", "vous")


class Reviews(Work):
    async def reviews(self) -> dict:
        cfg, day = await self.config(), st.today().isoformat()
        rows = await self.rows("SELECT r.*, COALESCE(p.name, '') AS project FROM dbv_reviews r LEFT JOIN dbv_projects p ON p.id = r.project_id "
                               "ORDER BY r.due_on, r.created_at, r.rowid")
        for r in rows:
            r["due"] = r["status"] == "a_envoyer" and r["due_on"] <= day
        return {"items": [r for r in rows if r["status"] == "a_envoyer"], "sent": [r for r in rows if r["status"] == "envoye"][::-1][:50],
                "due": sum(r["due"] for r in rows), "texts": {"tu": cfg["review_tu"], "vous": cfg["review_vous"]}}

    async def save_review(self, rid: str, data: dict) -> dict:
        row = {k: clean(data[k], n) for k, n in (("name", 200), ("phone", 40), ("email", 200)) if k in data}
        if "name" in row and not row["name"] or not rid and "name" not in row:
            raise Refused("Indique le nom du client.")
        if "tone" in data:
            if data["tone"] not in TONES:
                raise Refused("Choisis « tu » ou « vous ».")
            row["tone"] = data["tone"]
        if "due_on" in data:
            row["due_on"] = parse_day(data["due_on"]) or st.today().isoformat()
            row["notified_on"] = ""
        if rid:
            await self.one("dbv_reviews", rid, "Cette demande n'existe plus.")
        else:
            row = {"due_on": st.today().isoformat(), "created_at": st.now().isoformat(), **row}
        return await self.one("dbv_reviews", await self.put("dbv_reviews", row, rid), "Cette demande n'existe plus.")

    async def review_action(self, rid: str, action: str) -> None:
        r = await self.one("dbv_reviews", rid, "Cette demande n'existe plus.")
        status = {"sent": "envoye", "drop": "ecarte", "reopen": "a_envoyer"}.get(action)
        if not status:
            raise Refused("Action inconnue.")
        await self.put("dbv_reviews", {"status": status, "sent_on": st.today().isoformat() if action == "sent" else ""}, rid)
        if action == "sent" and r["project_id"]:
            await self.note_project(r["project_id"], "Demande d'avis envoyée.")

    # ── Notifications ──

    async def notice(self) -> dict:
        """Ce que le téléphone affiche. Pas de nom : l'écran verrouillé peut être vu par d'autres."""
        n = (await self.reviews())["due"]
        return {"title": "Avis à demander" if n else "EK Development", "url": "/#avis",
                "body": f"{n} messages sont prêts. Relis-les et envoie-les." if n > 1 else "Un message est prêt. Relis-le et envoie-le." if n else "Les notifications marchent."}

    async def subscribe(self, endpoint: str) -> None:
        check_endpoint(endpoint)
        await self.run("INSERT OR IGNORE INTO dbv_push (endpoint, created_at) VALUES (?, ?)", (endpoint, st.now().isoformat()))
        await self.run("DELETE FROM dbv_push WHERE endpoint NOT IN (SELECT endpoint FROM dbv_push ORDER BY created_at DESC, rowid DESC LIMIT 10)")

    async def unsubscribe(self, endpoint: str) -> None:
        await self.run("DELETE FROM dbv_push WHERE endpoint = ?", (endpoint,))

    async def notify(self, key_path: Path, client: httpx.AsyncClient | None = None) -> int:
        """Réveille chaque téléphone inscrit. Renvoie combien ont accepté."""
        own, ok = client is None, 0
        client = client or httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False)
        try:
            for r in await self.rows("SELECT endpoint FROM dbv_push"):
                try:
                    check_endpoint(r["endpoint"])
                    done = await client.post(r["endpoint"], headers={"TTL": "43200", "Urgency": "normal", "Authorization": vapid(key_path, r["endpoint"])})
                except (httpx.HTTPError, Refused):
                    continue
                if done.status_code in (404, 410):   # le téléphone s'est désinscrit
                    await self.unsubscribe(r["endpoint"])
                ok += done.is_success
        finally:
            if own:
                await client.aclose()
        return ok

    async def remind(self, key_path: Path, client: httpx.AsyncClient | None = None) -> int:
        """Une notification pour toutes les demandes arrivées à leur date, une seule fois."""
        day = st.today().isoformat()
        waiting = await self.rows("SELECT id FROM dbv_reviews WHERE status = 'a_envoyer' AND due_on <= ? AND notified_on = ''", (day,))
        if not waiting or not (n := await self.notify(key_path, client)):
            return 0
        for r in waiting:
            await self.put("dbv_reviews", {"notified_on": day}, r["id"])
        return n


def check_endpoint(endpoint: str) -> None:
    try:
        u = urlsplit(endpoint)
        good = u.scheme == "https" and u.port in (None, 443) and not u.username and any(
            (u.hostname or "") == h or (u.hostname or "").endswith("." + h) for h in PUSH_HOSTS)
    except ValueError:
        good = False
    if not good or len(endpoint) > 1000:
        raise Refused("Ce navigateur ne permet pas les notifications.")


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def push_key(path: Path) -> ec.EllipticCurvePrivateKey:
    """La clé qui prouve que la notification vient de ce serveur. Créée une fois, lisible par lui seul."""
    try:
        return serialization.load_pem_private_key(path.read_bytes(), None)
    except FileNotFoundError:
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(pem)
        try:
            os.link(tmp, path)   # échoue si un autre passage vient de la créer : on garde la première
        except FileExistsError:
            pass
        finally:
            tmp.unlink()
        return serialization.load_pem_private_key(path.read_bytes(), None)


def public_key(path: Path) -> str:
    return b64(push_key(path).public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


def vapid(path: Path, endpoint: str) -> str:
    u = urlsplit(endpoint)
    part = lambda x: b64(json.dumps(x, separators=(",", ":")).encode())   # noqa: E731
    text = part({"typ": "JWT", "alg": "ES256"}) + "." + part({"aud": f"https://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": SITE})
    r, s = decode_dss_signature(push_key(path).sign(text.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={text}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={public_key(path)}"


def key_file(db_path) -> Path:
    return Path(db_path).with_name("notifications.pem")


async def main() -> int:
    from sellbird.paths import PROJECT_ROOT
    db = PROJECT_ROOT / "data" / "sellbird.db"
    if 9 <= st.now().hour < 19:
        s = await Reviews(str(db)).ready()
        if n := await s.remind(key_file(db)):
            print(st.now().isoformat(), "notification reçue par", n, "appareil(s)")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
