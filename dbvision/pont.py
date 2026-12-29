"""Le pont entre le CRM et le reste : l'espace d'administration, l'assistant et la station.

Le tableau de bord reste sur 127.0.0.1:5555. Ce service écoute sur le réseau local, port 5560, et
n'accepte que trois correspondants, chacun avec son jeton et son adresse :

- ``portail``  l'application web, qui a déjà vérifié la personne connectée. Elle affiche le CRM sous
  ``/crm`` et lui passe les demandes pour la station ;
- ``jarvis``   l'assistant WhatsApp. Il lit le CRM, y ajoute des prospects, et relaie la station,
  l'agenda et les automatisations : c'est lui qui vient chercher les demandes, aucune porte ne
  s'ouvre chez lui ;
- ``station``  le PC des IA. Lui aussi appelle, jamais l'inverse : ses discussions, ses processus, et
  les tubes en direct (terminal, bureau), ouverts à la demande du portail.

Par ce chemin, l'assistant ne peut ni valider ni envoyer un email. Les jetons et les adresses sont dans
``data/pont.json`` (créé par ``python -m dbvision.pont init <adresse du portail> <adresse de l'assistant>``,
complété par ``python -m dbvision.pont ajoute station <adresse du PC>``).
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import re
import secrets
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from dbvision.gate import MAX_BODY, UPSTREAM, online_auth

PORT = 5560
BASE = "/crm"
WEB = Path(__file__).resolve().parent.parent / "sellbird" / "web"
# Ce que la page du CRM utilise, et rien d'autre : ni les clés, ni les réglages de Sellbird.
ALLOWED = re.compile(
    r"GET /|GET /static/(auth\.js|dbv/[\w.-]+|fonts/[\w.-]+)|(GET|POST) /api/dbv/[\w./%:@-]+|POST /api/outbox/[\w%-]+/[\w-]+"
    r"|POST /api/sending/(pause|resume)|POST /api/sellbird/start")
TEXTS = ("text/html", "text/css", "text/javascript", "application/javascript", "application/manifest+json")
ORDER_SECONDS = 180      # sans réponse de l'assistant après ce délai, la demande est donnée pour perdue
FRESH_SECONDS = 180      # au-delà, l'état affiché est signalé comme ancien
ANSWER_SECONDS = 45      # une action rapide (agenda, automatisation) répond dans ce délai, ou n'a pas marché
QUICK = ("agenda", "organiser", "relire", "n8n", "mail", "reveiller", "apercu")
PC = ("etat", "nouveau", "envoyer", "regler", "arreter", "dire", "couper", "archiver", "ouvrir", "sous", "fermer", "processus", "tuer", "charger", "bureau")
TUBES = 6                # terminal et bureau ouverts en même temps, au plus
BEAT = 15                # un battement garde un tube ouvert quand rien ne passe
STATES = ("station", "workflows", "jour", "atelier")
STOPPED = ("opposition", "non_interesse")
# Ce que l'assistant peut noter, et ce que cela devient dans le CRM.
NOTED = {"a_contacter": "a_contacter", "contacte": "contacte", "gagne": "client", "refus": "non_interesse", "ecarte": "non_interesse"}


def write(path: Path, data) -> None:
    tmp = path.with_suffix(".tmp")
    with os.fdopen(os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


APART = re.compile(r"@font-face\s*\{[^}]*\}|@keyframes\s+[\w-]+\s*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}")


def nest(css: str) -> str:
    """Dans l'administration, le style du CRM ne touche que ses propres blocs (class="crm")."""
    inside = re.sub(r"(?m)(^|[\s}])(?::root|body) \{", r"\1& {", APART.sub("", css))
    return "\n".join(APART.findall(css)) + "\n.crm {\n" + inside + "\n}\n"


def frame(kind: int, data: bytes = b"") -> bytes:
    """Dans un tube : 0 un battement, 1 des octets, 2 pourquoi il se ferme."""
    return bytes([kind]) + len(data).to_bytes(3, "big") + data


def rebase(text: str, name: str) -> str:
    """Les pages du CRM, déplacées sous /crm."""
    if name == "app.css":
        text = nest(text)
    text = re.sub(r"""(["'`(])/(static|api)/""", rf"\1{BASE}/\2/", text)
    text = text.replace("<body>", '<body class="crm">')
    if name == "manifest.json":
        text = text.replace('"/"', f'"{BASE}"')
    if name == "sw.js":
        text = text.replace("'/#", f"'{BASE}#").replace("data || '/'", f"data || '{BASE}'")
    return text


class Relay:
    """Les demandes pour la station, et le dernier état connu. Une demande n'est remise qu'une fois."""

    def __init__(self, path: Path | None, name: str = "L'assistant", longest: int = 1000):
        self.path, self.name, self.longest = path, name, longest
        try:
            self.data = json.loads(path.read_text()) if path else {}
        except (FileNotFoundError, ValueError):
            self.data = {}
        self.data = {"orders": [], "state": {}, "seen": 0, **self.data}
        self.quick, self.waiting, self.wake = [], {}, asyncio.Event()

    def save(self) -> None:
        if self.path:
            write(self.path, self.data)

    def ask(self, order: dict) -> dict:
        waiting = [o for o in self.data["orders"] if o["status"] == "attente"]
        if len(waiting) >= 10:
            raise ValueError("Trop de demandes en attente. L'assistant ne répond peut-être plus.")
        order = {"id": secrets.token_hex(8), "status": "attente", "at": time.time(), "answer": "", **order}
        self.data["orders"] = (self.data["orders"] + [order])[-30:]
        self.save()
        self.wake.set()
        return order

    async def act(self, kind: str, data: dict) -> str:
        """Une action rapide : on attend sa réponse. Rien n'est gardé si l'assistant ne vient pas la chercher."""
        if len(self.waiting) >= 20:
            raise ValueError("Trop de demandes en même temps. Réessaie dans un instant.")
        order = {"id": secrets.token_hex(8), "type": kind, "data": data}
        done = self.waiting[order["id"]] = asyncio.get_running_loop().create_future()
        self.quick.append(order)
        self.wake.set()
        try:
            ok, text = await asyncio.wait_for(done, ANSWER_SECONDS)
        except TimeoutError:
            if order in self.quick:
                raise ValueError(f"{self.name} ne répond pas. Rien n'a été changé.") from None
            raise ValueError("Pas de réponse à temps. Vérifie si c'est fait avant de recommencer.") from None
        finally:
            self.waiting.pop(order["id"], None)
            self.quick = [o for o in self.quick if o is not order]
        if not ok:
            raise ValueError(text or "Ça n'a pas marché.")
        return text

    def exchange(self, state: dict, answers: list) -> list:
        """L'assistant passe : il rend compte et repart avec les nouvelles demandes."""
        by_id = {o["id"]: o for o in self.data["orders"]}
        for a in answers:
            if not isinstance(a, dict):
                continue
            if (f := self.waiting.get(str(a.get("id")))) and not f.done():
                f.set_result((a.get("ok") is True, str(a.get("text") or "")[:self.longest]))
            elif o := by_id.get(str(a.get("id"))):
                o.update(status="faite" if a.get("ok") is True else "refusee", answer=str(a.get("text") or "")[:300])
        self.data["state"].update({k: v for k, v in state.items() if k in STATES})
        self.data["seen"] = time.time()
        todo = [o for o in self.data["orders"] if o["status"] == "attente"]
        for o in todo:
            o.update(status="remise", at=time.time())
        if state or answers or todo:
            self.save()
        quick, self.quick = self.quick, []
        self.wake.clear()
        return [{k: o[k] for k in ("id", "type", "project", "text")} for o in todo] + quick

    def fresh(self) -> dict:
        return {"seen": self.data["seen"], "fresh": time.time() - self.data["seen"] < FRESH_SECONDS}

    def view(self) -> dict:
        now = time.time()
        orders = [{**o, "status": "perdue" if o["status"] == "remise" and now - o["at"] > ORDER_SECONDS else o["status"]}
                  for o in self.data["orders"][-6:]]
        return {"station": self.data["state"].get("station"), "orders": orders[::-1], **self.fresh()}


class Tube:
    """Un passage en direct entre un écran du portail et le PC, le temps d'une session."""

    def __init__(self):
        self.down, self.up, self.closed = asyncio.Queue(64), asyncio.Queue(2000), False

    def close(self) -> None:
        self.closed = True
        while not self.down.empty():      # libère le PC s'il attendait de la place
            self.down.get_nowait()
        self.down.put_nowait(None)
        while self.up.full():
            self.up.get_nowait()
        self.up.put_nowait(None)


def build(data_dir: Path, transport: httpx.AsyncBaseTransport | None = None) -> Starlette:
    data_dir = Path(data_dir)
    who = json.loads((data_dir / "pont.json").read_text())
    relay = Relay(data_dir / "pont-etat.json")
    pc, tubes = Relay(None, "Le PC", 3_000_000), {}
    auth_js = (f"window.DBV_RETOUR = '/admin';\n" + rebase(online_auth((WEB / "auth.js").read_text(encoding="utf-8")), "auth.js"))
    client = httpx.AsyncClient(base_url=UPSTREAM, transport=transport, timeout=300, trust_env=False)

    async def body(request: Request, limit: int = 200_000) -> bytes | None:
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > limit:
                return None
        return raw

    async def fields(request: Request, limit: int = 200_000) -> dict:
        try:
            data = json.loads(await body(request, limit) or b"{}")
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    def headers() -> dict:
        token = (data_dir / "dashboard-token").read_text().strip()
        return {"host": "127.0.0.1:5555", "authorization": f"Bearer {token}", "origin": UPSTREAM}

    async def crm(path: str, data: dict | None = None):
        """Une demande au CRM. Un refus garde son message."""
        r = await client.request("GET" if data is None else "POST", "/api/dbv" + path, json=data, headers=headers())
        out = r.json()
        if r.status_code >= 400:
            raise ValueError(str(out.get("error") or "Le CRM a refusé.") if isinstance(out, dict) else "Le CRM a refusé.")
        return out

    # ── Le portail ──

    async def page(request: Request) -> Response:
        raw_path = (request.scope.get("raw_path") or request.url.path.encode()).split(b"?")[0].decode("latin-1")
        path = raw_path[len(BASE):] or "/"
        if ".." in path or "%2f" in path.lower() or "%2e" in path.lower() or not ALLOWED.fullmatch(f"{request.method} {path}"):
            return JSONResponse({"error": "Adresse inconnue."}, 404)
        if path == "/static/auth.js":
            return Response(auth_js, media_type="text/javascript; charset=utf-8")
        content = await body(request, MAX_BODY)
        if content is None:
            return JSONResponse({"error": "Envoi trop volumineux."}, 413)
        query = request.scope["query_string"]
        url = httpx.URL(UPSTREAM).copy_with(raw_path=path.encode("latin-1") + (b"?" + query if query else b""))
        sent = headers()
        if request.method == "GET":
            sent.pop("origin")
        if kind := request.headers.get("content-type"):
            sent["content-type"] = kind
        r = await client.request(request.method, url, content=content or None, headers=sent)
        keep = {k: v for k, v in r.headers.items() if k in ("content-type", "content-security-policy", "content-disposition")}
        out, name = r.content, path.rsplit("/", 1)[-1]
        if r.status_code == 200 and not path.startswith("/api/") and (r.headers.get("content-type", "").startswith(TEXTS) or name == "manifest.json"):
            out = rebase(r.text, name).encode()
        if path == "/api/dbv/notice" and r.status_code == 200:
            notice = r.json()
            if str(notice.get("url", "")).startswith("/"):
                notice["url"] = BASE + notice["url"][1:]
            out = json.dumps(notice).encode()
        return Response(out, r.status_code, keep)

    async def summary() -> dict:
        d, b = await crm("/day"), await crm("/board")
        return {"to_read": len(d["emails"]) + len(d["follow"]), "calls": len(d["calls"]), "queued": len(d["queued"]),
                "meetings": len(d["meetings"]), "sent_today": d["done"]["emails"], "sending": d["sending"],
                "late": sum(t.get("when") == "retard" for t in b["todos"]), "todos": len(b["todos"]),
                "replies": [t["title"].removeprefix("Répondre à ") for t in b["todos"] if t["title"].startswith("Répondre à ")],
                "to_convert": len(b["to_convert"]), "projects": b["active"], "signed_month": b["signed_month"]}

    async def portal_summary(request: Request):
        return await summary()

    async def portal_projects(request: Request):
        """Les projets signés, avec de quoi créer la fiche du client."""
        found = [p for p in await crm("/projects") if p["status"] != "annule"]
        people = {p["id"]: p for p in await crm("/people")} if any(p["prospect_id"] for p in found) else {}
        out = []
        for p in found:
            who_ = people.get(p["prospect_id"], {})
            out.append({"id": p["id"], "ref": p["ref"], "name": p["name"], "company": p["company"] or who_.get("company", ""),
                        "contact": p["contact"] or who_.get("name", ""), "email": who_.get("email", ""),
                        "phone": who_.get("call_phone") or who_.get("phone") or "", "service": p["service"]})
        return {"projects": out}

    async def portal_note(request: Request):
        await crm(f"/projects/{request.path_params['pid']}/note", {"text": str((await fields(request)).get("text") or "")[:500]})
        return {"ok": True}

    async def station(request: Request):
        return relay.view()

    async def station_ask(request: Request):
        b = await fields(request)
        kind, project, text = str(b.get("type")), str(b.get("project") or ""), str(b.get("text") or "").strip()
        if kind not in ("nouveau", "message", "arreter"):
            raise ValueError("Demande inconnue.")
        if kind != "nouveau" and not re.fullmatch(r"[0-9a-f]{6}", project):
            raise ValueError("Projet inconnu.")
        if kind != "arreter" and not text:
            raise ValueError("Écris ta demande.")
        if len(text) > 5000:
            raise ValueError("La demande est trop longue : 5000 caractères au plus.")
        return relay.ask({"type": kind, "project": project, "text": text})

    async def day(request: Request):
        """L'agenda et le reste, déposés par l'assistant, avec ce que le CRM prévoit."""
        try:
            b = await crm("/todos")
            found = {"todos": [{k: t.get(k) or "" for k in ("id", "source", "kind", "title", "due_on", "priority", "project", "person", "prospect_id")}
                               for t in b["items"] if t.get("due_on")][:200],
                     "meetings": await crm("/meetings")}
        except (ValueError, httpx.HTTPError, OSError):
            found = None
        return {"jour": relay.data["state"].get("jour"), "crm": found, **relay.fresh()}

    async def robots(request: Request):
        state = relay.data["state"]
        return {"workflows": state.get("workflows"), "atelier": state.get("atelier"), **relay.fresh()}

    async def act(request: Request):
        b = await fields(request)
        if b.get("type") not in QUICK or not isinstance(b.get("data"), dict):
            raise ValueError("Demande inconnue.")
        return {"text": await relay.act(b["type"], b["data"])}

    # ── Le PC des IA, vu du portail ──

    async def pc_do(request: Request):
        b = await fields(request, 400_000)
        if b.get("type") not in PC or not isinstance(b.get("data"), dict):
            raise ValueError("Demande inconnue.")
        if time.time() - pc.data["seen"] > 40:
            return JSONResponse({"error": "Le PC dort ou ne répond pas.", "dort": True}, 409)
        return Response(await pc.act(b["type"], b["data"]) or "{}", media_type="application/json")

    async def tube_open(request: Request):
        b = await fields(request)
        if b.get("genre") not in ("terminal", "bureau"):
            raise ValueError("Demande inconnue.")
        if time.time() - pc.data["seen"] > 40:
            raise ValueError("Le PC dort ou ne répond pas.")
        if len(tubes) >= TUBES:
            raise ValueError("Trop de terminaux ou de bureaux ouverts. Ferme un onglet, puis réessaie.")
        name, t = secrets.token_hex(16), Tube()
        tubes[name] = t

        async def start():
            try:
                await pc.act("tube", {**b, "tube": name})
            except ValueError as e:
                if not t.closed:
                    await t.down.put(frame(2, str(e)[:300].encode()))
                    await t.down.put(None)

        async def flow():
            starting = asyncio.create_task(start())
            try:
                while True:
                    try:
                        piece = await asyncio.wait_for(t.down.get(), BEAT)
                    except TimeoutError:
                        if time.time() - pc.data["seen"] > 60:
                            yield frame(2, "Le PC s'est mis en veille.".encode())
                            return
                        piece = frame(0)
                    if piece is None:
                        return
                    yield piece
            finally:
                starting.cancel()
                tubes.pop(name, None)
                t.close()
        return StreamingResponse(flow(), media_type="application/octet-stream", headers={"x-tube": name})

    async def tube_write(request: Request):
        t, raw = tubes.get(request.path_params["name"]), await body(request, 1_000_000)
        if not t or t.closed or raw is None or t.up.full():
            raise ValueError("Cette session est fermée.")
        t.up.put_nowait(frame(1, raw))
        return {"ok": True}

    async def tube_size(request: Request):
        b, name = await fields(request), request.path_params["name"]
        if name in tubes:
            await pc.act("taille", {"tube": name, "cols": b.get("cols"), "rows": b.get("rows")})
        return {"ok": True}

    # ── Le PC des IA, de son côté ──

    async def pc_exchange(request: Request):
        b = await fields(request, 6_000_000)
        orders = pc.exchange({}, b.get("answers") if isinstance(b.get("answers"), list) else [])
        if not orders and b.get("wait") is True:
            try:
                await asyncio.wait_for(pc.wake.wait(), 15)
            except TimeoutError:
                pass
            orders = pc.exchange({}, [])
        return {"orders": orders}

    async def pc_up(request: Request):
        """Ce qui est tapé ou cliqué, vers le PC."""
        t = tubes.get(request.path_params["name"])
        if not t:
            raise ValueError("Cette session est fermée.")

        async def flow():
            while not t.closed:
                try:
                    piece = await asyncio.wait_for(t.up.get(), BEAT)
                except TimeoutError:
                    piece = frame(0)
                if piece is None:
                    return
                yield piece
        return StreamingResponse(flow(), media_type="application/octet-stream")

    async def pc_down(request: Request):
        """Ce que montre le PC, vers l'écran, au rythme où l'écran le lit."""
        t = tubes.get(request.path_params["name"])
        if not t:
            raise ValueError("Cette session est fermée.")
        async for piece in request.stream():
            if t.closed:
                break
            for i in range(0, len(piece), 1 << 20):
                await t.down.put(frame(1, piece[i:i + (1 << 20)]))
        if not t.closed:
            await t.down.put(None)
        return {"ok": True}

    # ── L'assistant ──

    async def exchange(request: Request):
        b = await fields(request, 2_000_000)
        state = b.get("state") if isinstance(b.get("state"), dict) else {}
        orders = relay.exchange(state, b.get("answers") if isinstance(b.get("answers"), list) else [])
        wait = b.get("wait")
        if not orders and isinstance(wait, int) and 0 < wait <= 20:   # il reste au téléphone : une demande part aussitôt
            try:
                await asyncio.wait_for(relay.wake.wait(), wait)
            except TimeoutError:
                pass
            orders = relay.exchange({}, [])
        return {"orders": orders}

    async def assistant_summary(request: Request):
        people = [p for p in await crm("/people") if p["status"] not in STOPPED]
        return {**await summary(), "prospects": [{"id": p["id"], "organisation": p["company"], "contact": p["name"], "statut": p["status"]}
                                                 for p in people[:150]]}

    async def assistant_add(request: Request):
        b = await fields(request)
        text = lambda k, n=300: str(b.get(k) or "").strip()[:n]   # noqa: E731
        p = await crm("/people", {"company": text("organisation", 80), "email": text("email", 200), "website": text("site"),
                                  "category": text("categorie", 30), "context": text("contexte"), "context_source": text("source"),
                                  "event": text("evenement"), "source_url": text("source") or text("site"), "country": text("pays", 60)})
        return {"id": p["id"], "organisation": p["company"]}

    async def assistant_note(request: Request):
        b = await fields(request)
        pid, status, note = str(b.get("id") or ""), str(b.get("statut") or ""), str(b.get("note") or "")[:500]
        if not re.fullmatch(r"[\w-]{1,64}", pid):
            raise ValueError("Prospect inconnu.")
        person = (await crm("/people/" + pid))["person"]
        if status == "stop":
            await crm(f"/people/{pid}/oppose", {"note": note})
        elif status in ("repondu", "rdv"):
            await crm(f"/people/{pid}/replied", {"note": note or ("Rendez-vous" if status == "rdv" else "")})
        elif status == "reporter":
            tasks = (await crm("/people/" + pid))["tasks"]
            if not tasks:
                raise ValueError("Rien n'est prévu pour ce prospect.")
            for t in tasks:
                await crm(f"/tasks/{t['id']}/postpone", {"on": str(b.get("date") or "")})
        elif status in NOTED:
            await crm("/people/" + pid, {"status": NOTED[status]})
            if note:
                await crm(f"/people/{pid}/note", {"note": note})
        else:
            raise ValueError("Statut inconnu.")
        return {"organisation": person["company"]}

    def only(name: str, handler):
        """Le bon jeton, depuis la bonne machine."""
        async def check(request: Request) -> Response:
            given = request.headers.get("authorization", "").encode()
            good = name in who and hmac.compare_digest(given, ("Bearer " + who[name]["jeton"]).encode())
            if not good or not request.client or request.client.host not in who[name]["adresses"]:
                return JSONResponse({"error": "Refusé."}, 401)
            try:
                out = await handler(request)
            except ValueError as e:
                return JSONResponse({"error": str(e)[:300]}, 409)
            except (httpx.HTTPError, OSError):
                return JSONResponse({"error": "Le CRM redémarre. Réessaie dans un instant."}, 502)
            return out if isinstance(out, Response) else JSONResponse(out)
        return check

    @asynccontextmanager
    async def lifespan(app):
        yield
        await client.aclose()

    portal, helper, machine, post = (lambda h: only("portail", h)), (lambda h: only("jarvis", h)), (lambda h: only("station", h)), ["POST"]
    return Starlette(lifespan=lifespan, routes=[
        Route("/portail/resume", portal(portal_summary)), Route("/portail/projets", portal(portal_projects)),
        Route("/portail/projets/{pid:str}/note", portal(portal_note), methods=post),
        Route("/portail/station", portal(station)), Route("/portail/station", portal(station_ask), methods=post),
        Route("/portail/journee", portal(day)), Route("/portail/automatisations", portal(robots)),
        Route("/portail/agir", portal(act), methods=post),
        Route("/portail/pc", portal(pc_do), methods=post), Route("/portail/tube", portal(tube_open), methods=post),
        Route("/portail/tube/{name:str}", portal(tube_write), methods=post), Route("/portail/tube/{name:str}/taille", portal(tube_size), methods=post),
        Route("/station/liaison", machine(pc_exchange), methods=post),
        Route("/station/tube/{name:str}", machine(pc_up)), Route("/station/tube/{name:str}", machine(pc_down), methods=post),
        Route("/jarvis/liaison", helper(exchange), methods=post), Route("/jarvis/resume", helper(assistant_summary)),
        Route("/jarvis/prospect", helper(assistant_add), methods=post), Route("/jarvis/statut", helper(assistant_note), methods=post),
        Route(BASE, portal(page), methods=["GET"]), Route(BASE + "/{path:path}", portal(page), methods=["GET", "POST"]),
    ])


def main(argv: list[str]) -> int:
    from sellbird.paths import PROJECT_ROOT
    data = PROJECT_ROOT / "data"
    if argv[:1] == ["init"] and len(argv) == 3:
        if (data / "pont.json").exists():
            print("Déjà créé : data/pont.json")
            return 1
        write(data / "pont.json", {n: {"jeton": secrets.token_urlsafe(48), "adresses": a.split(",")} for n, a in zip(("portail", "jarvis"), argv[1:])})
        print("Créé : data/pont.json")
    elif argv[:2] == ["ajoute", "station"] and len(argv) == 3:
        known = json.loads((data / "pont.json").read_text())
        if "station" in known:
            print("Déjà dans data/pont.json")
            return 1
        write(data / "pont.json", {**known, "station": {"jeton": secrets.token_urlsafe(48), "adresses": argv[2].split(",")}})
        print("Ajouté à data/pont.json")
    elif not argv:
        import uvicorn
        uvicorn.run(build(data), host="0.0.0.0", port=PORT, log_level="warning", proxy_headers=False, server_header=False, date_header=False)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
