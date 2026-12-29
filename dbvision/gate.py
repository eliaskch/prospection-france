"""La porte d'entrée en ligne : ouverte par Touch ID ou Face ID.

Le tableau de bord reste sur 127.0.0.1:5555. Cette porte écoute sur
127.0.0.1:5556, derrière Caddy (HTTPS), et ne laisse passer qu'une session
ouverte avec une clé d'accès (passkey). Pas de mot de passe : rien à voler ni à
deviner. Une clé ne s'ajoute qu'avec un code à usage unique créé sur le serveur :

    python -m dbvision.gate code      un lien valable 15 minutes
    python -m dbvision.gate reset     retire toutes les clés et ferme les sessions
"""

from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

import httpx
import webauthn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import AuthenticatorSelectionCriteria, ResidentKeyRequirement, UserVerificationRequirement

UPSTREAM = "http://127.0.0.1:5555"
COOKIE = "__Host-dbv"
SESSION_SECONDS = 30 * 86400
CODE_SECONDS = 15 * 60
CHALLENGE_SECONDS = 300
MAX_BODY = 5_000_000
WEB = Path(__file__).resolve().parent.parent / "sellbird" / "web"
HEADERS = {
    "strict-transport-security": "max-age=31536000", "x-content-type-options": "nosniff", "x-frame-options": "DENY",
    "referrer-policy": "same-origin", "cache-control": "no-store", "x-robots-tag": "noindex, nofollow",
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
PUBLIC = {"/connexion": ("connexion.html", "text/html; charset=utf-8"), "/connexion.js": ("connexion.js", "text/javascript; charset=utf-8"),
          "/connexion/app.css": ("app.css", "text/css; charset=utf-8"), "/connexion/logo.svg": ("logo-ek.svg", "image/svg+xml"),
          "/static/dbv/manifest.json": ("manifest.json", "application/manifest+json"), "/static/dbv/icon.png": ("icon.png", "image/png"),
          "/static/fonts/geist.woff2": ("../fonts/geist.woff2", "font/woff2")}


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class Vault:
    """Clés publiques, sessions et code en attente. Les secrets n'y sont que hachés."""

    def __init__(self, path: Path):
        self.path = Path(path)

    @contextmanager
    def edit(self):
        lock = os.open(self.path.with_suffix(".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = self.read()
            before = json.dumps(data, sort_keys=True)
            yield data
            if json.dumps(data, sort_keys=True) != before:
                tmp = self.path.with_suffix(".tmp")
                with os.fdopen(os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w") as f:
                    json.dump(data, f)
                os.replace(tmp, self.path)
        finally:
            os.close(lock)

    def read(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            data = {}
        return {"keys": [], "sessions": {}, "code": None, **data}

    def new_code(self) -> str:
        code = secrets.token_urlsafe(32)
        with self.edit() as d:
            d["code"] = {"hash": digest(code), "until": time.time() + CODE_SECONDS}
        return code

    def code_ok(self, code: str, data: dict | None = None) -> bool:
        wait = (data or self.read())["code"]
        return bool(wait and code and wait["until"] > time.time() and hmac.compare_digest(wait["hash"], digest(code)))

    def open_session(self, data: dict) -> str:
        token, now = secrets.token_urlsafe(32), time.time()
        data["sessions"] = {k: v for k, v in data["sessions"].items() if v > now}
        data["sessions"][digest(token)] = now + SESSION_SECONDS
        return token

    def session_ok(self, token: str) -> bool:
        return bool(token) and self.read()["sessions"].get(digest(token), 0) > time.time()

    def reset(self) -> None:
        with self.edit() as d:
            d.update(keys=[], sessions={}, code=None)


def online_auth(source: str) -> str:
    """auth.js de Sellbird, pour une session par cookie : la clé du serveur ne va jamais au navigateur."""
    for old, new in (("o.credentials = 'omit'", "o.credentials = 'same-origin'"),
                     ("if (token) headers.set('Authorization', 'Bearer ' + token);", "")):
        if source.count(old) != 1:
            raise RuntimeError("auth.js a changé : la porte en ligne doit être adaptée.")
        source = source.replace(old, new)
    return "window.DBV_ONLINE = true;\n" + source


def build(domain: str, data_dir: Path, transport: httpx.AsyncBaseTransport | None = None) -> Starlette:
    origin, vault = f"https://{domain}", Vault(Path(data_dir) / "connexion.json")
    challenges: dict[str, tuple[float, str]] = {}
    auth_js = online_auth((WEB / "auth.js").read_text(encoding="utf-8"))
    client = httpx.AsyncClient(base_url=UPSTREAM, transport=transport, timeout=300, trust_env=False)

    def answer(body, status=200, **kw):
        r = JSONResponse(body, status, **kw)
        r.headers.update(HEADERS)
        return r

    def challenge(kind: str, value: bytes) -> None:
        now = time.time()
        for k in [k for k, v in challenges.items() if v[0] < now]:
            del challenges[k]
        while len(challenges) >= 500:
            del challenges[next(iter(challenges))]
        challenges[bytes_to_base64url(value)] = (now + CHALLENGE_SECONDS, kind)

    def take(credential: dict, kind: str) -> bytes | None:
        """Le défi signé, s'il vient d'ici et n'a jamais servi."""
        try:
            value = json.loads(base64url_to_bytes(credential["response"]["clientDataJSON"]))["challenge"]
            until, known = challenges.pop(value)
        except Exception:
            return None
        return base64url_to_bytes(value) if known == kind and until > time.time() else None

    async def body(request: Request) -> dict:
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > 100_000:
                return {}
        try:
            data = json.loads(raw)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def signed_in(token: str) -> Response:
        r = answer({"ok": True})
        r.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, secure=True, httponly=True, samesite="lax", path="/")
        return r

    async def public(request: Request) -> Response:
        name, kind = PUBLIC[request.url.path]
        return Response((WEB / "dbv" / name).read_bytes(), media_type=kind, headers={**HEADERS, "content-security-policy": CSP})

    async def options(request: Request) -> Response:
        o = webauthn.generate_authentication_options(rp_id=domain, user_verification=UserVerificationRequirement.REQUIRED)
        challenge("login", o.challenge)
        return answer(json.loads(webauthn.options_to_json(o)))

    async def verify(request: Request) -> Response:
        credential = await body(request)
        expected = take(credential, "login")
        with vault.edit() as d:
            key = next((k for k in d["keys"] if k["id"] == credential.get("id")), None)
            try:
                if expected is None or key is None:
                    raise ValueError
                done = webauthn.verify_authentication_response(
                    credential=credential, expected_challenge=expected, expected_rp_id=domain, expected_origin=origin,
                    credential_public_key=base64url_to_bytes(key["public"]), credential_current_sign_count=key["count"],
                    require_user_verification=True)
            except Exception:
                return answer({"error": "Connexion refusée. Réessaie."}, 401)
            key["count"] = done.new_sign_count
            token = vault.open_session(d)
        return signed_in(token)

    async def enroll_options(request: Request) -> Response:
        if not vault.code_ok(str((await body(request)).get("code") or "")):
            return answer({"error": "Ce lien a expiré ou a déjà servi. Crée un nouveau lien sur le serveur."}, 403)
        o = webauthn.generate_registration_options(
            rp_id=domain, rp_name="EK Development", user_name="Elias Koch", user_id=b"dbvision-owner",
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED))
        challenge("enroll", o.challenge)
        return answer(json.loads(webauthn.options_to_json(o)))

    async def enroll(request: Request) -> Response:
        b = await body(request)
        credential = b.get("credential") if isinstance(b.get("credential"), dict) else {}
        expected = take(credential, "enroll")
        with vault.edit() as d:
            if expected is None or not vault.code_ok(str(b.get("code") or ""), d):
                return answer({"error": "Ce lien a expiré ou a déjà servi. Crée un nouveau lien sur le serveur."}, 403)
            try:
                done = webauthn.verify_registration_response(
                    credential=credential, expected_challenge=expected, expected_rp_id=domain, expected_origin=origin,
                    require_user_verification=True)
            except Exception:
                return answer({"error": "La clé n'a pas pu être créée. Réessaie."}, 400)
            cid = bytes_to_base64url(done.credential_id)
            d["keys"] = [k for k in d["keys"] if k["id"] != cid] + [
                {"id": cid, "public": bytes_to_base64url(done.credential_public_key), "count": done.sign_count, "created": time.time()}]
            d["code"] = None
            token = vault.open_session(d)
        return signed_in(token)

    async def leave(request: Request) -> Response:
        with vault.edit() as d:
            d["sessions"].pop(digest(request.cookies.get(COOKIE, "")), None)
        r = answer({"ok": True})
        r.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
        return r

    async def proxy(request: Request) -> Response:
        path = request.url.path
        if not vault.session_ok(request.cookies.get(COOKIE, "")):
            if request.method == "GET" and path == "/":
                return RedirectResponse("/connexion", 303, headers=HEADERS)
            return answer({"error": "Connecte-toi d'abord."}, 401)
        if path == "/static/auth.js":
            return Response(auth_js, media_type="text/javascript; charset=utf-8", headers=HEADERS)
        content = b""
        async for chunk in request.stream():
            content += chunk
            if len(content) > MAX_BODY:
                return answer({"error": "Envoi trop volumineux."}, 413)
        headers = {k: v for k, v in request.headers.items() if k in ("accept", "content-type", "sec-fetch-mode", "sec-fetch-dest", "sec-fetch-site")}
        try:
            token = (Path(data_dir) / "dashboard-token").read_text().strip()
        except OSError:
            return answer({"error": "Le logiciel démarre. Réessaie dans un instant."}, 503)
        headers.update(host="127.0.0.1:5555", authorization=f"Bearer {token}")
        if request.method not in ("GET", "HEAD"):
            headers["origin"] = UPSTREAM
        raw = request.scope.get("raw_path") or path.encode()
        url = httpx.URL(UPSTREAM).copy_with(raw_path=raw.split(b"?")[0] + (b"?" + request.scope["query_string"] if request.scope["query_string"] else b""))
        try:
            r = await client.request(request.method, url, content=content or None, headers=headers)
        except httpx.HTTPError:
            return answer({"error": "Le logiciel redémarre. Réessaie dans un instant."}, 502)
        keep = {k: v for k, v in r.headers.items() if k in ("content-type", "content-security-policy", "content-disposition", "cross-origin-opener-policy")}
        return Response(r.content, r.status_code, {**keep, **HEADERS})

    def guarded(handler):
        """Bon domaine et, pour toute action, une requête qui vient de nos propres pages."""
        async def check(request: Request) -> Response:
            if request.headers.getlist("host") != [domain]:
                return answer({"error": "Adresse inconnue."}, 400)
            sent = request.headers.getlist("origin")
            if (sent and sent != [origin]) or (request.method not in ("GET", "HEAD") and not sent):
                return answer({"error": "Requête refusée."}, 403)
            return await handler(request)
        return check

    @asynccontextmanager
    async def lifespan(app):
        yield
        await client.aclose()

    post = ["POST"]
    return Starlette(lifespan=lifespan, routes=[
        *[Route(p, guarded(public), methods=["GET"]) for p in PUBLIC],
        Route("/connexion/options", guarded(options), methods=post), Route("/connexion/verifier", guarded(verify), methods=post),
        Route("/connexion/ajout/options", guarded(enroll_options), methods=post), Route("/connexion/ajout", guarded(enroll), methods=post),
        Route("/deconnexion", guarded(leave), methods=post),
        Route("/{path:path}", guarded(proxy), methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]),
    ])


def main(argv: list[str]) -> int:
    from sellbird.paths import PROJECT_ROOT
    domain, data = os.environ.get("DBVISION_DOMAIN", "crm.ek-dev.com"), PROJECT_ROOT / "data"
    if argv == ["code"]:
        print(f"https://{domain}/connexion#code={Vault(data / 'connexion.json').new_code()}")
    elif argv == ["reset"]:
        Vault(data / "connexion.json").reset()
        print("Toutes les clés sont retirées.")
    elif not argv:
        import uvicorn
        uvicorn.run(build(domain, data), host="127.0.0.1", port=5556, log_level="warning", proxy_headers=False,
                    server_header=False, date_header=False)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
