"""Le pont : chacun son jeton, sa machine et ses droits ; le CRM s'affiche sous /crm sans jamais livrer sa clé."""

import json
import re

import httpx
import pytest
from starlette.testclient import TestClient

pytest.importorskip("webauthn")
from dbvision import pont  # noqa: E402

SECRET = "cle-du-serveur"
P, J = {"authorization": "Bearer portail-secret"}, {"authorization": "Bearer jarvis-secret"}


class Server:
    """Le tableau de bord, en faux : il note ce qu'il reçoit."""

    def __init__(self):
        self.seen, self.answers = [], {}

    def __call__(self, request):
        path = request.url.raw_path.decode()
        self.seen.append((request.method, path, dict(request.headers), request.content.decode()))
        if path in self.answers:
            return httpx.Response(200, json=self.answers[path])
        if path.startswith("/static/") or path == "/":
            file = pont.WEB / ("dbv/index.html" if path == "/" else path.removeprefix("/static/"))
            kind = {"html": "text/html", "js": "text/javascript", "css": "text/css", "json": "application/json", "svg": "image/svg+xml"}[file.suffix[1:]]
            return httpx.Response(200, content=file.read_bytes(), headers={"content-type": kind + "; charset=utf-8", "content-security-policy": "default-src 'self'", "set-cookie": "x=1"})
        return httpx.Response(409, json={"error": "Refus du CRM."}) if "refus" in path else httpx.Response(200, json={"ok": True})


@pytest.fixture
def server():
    return Server()


@pytest.fixture
def app(tmp_path, server):
    (tmp_path / "pont.json").write_text(json.dumps({"portail": {"jeton": "portail-secret", "adresses": ["10.0.0.1"]},
                                                    "jarvis": {"jeton": "jarvis-secret", "adresses": ["10.0.0.2"]}}))
    (tmp_path / "dashboard-token").write_text(SECRET)
    return lambda: pont.build(tmp_path, httpx.MockTransport(server))


@pytest.fixture
def portal(app):
    with TestClient(app(), client=("10.0.0.1", 1), headers=P) as c:
        yield c


def test_chacun_son_jeton_et_sa_machine(app, server):
    built = app()
    for client, headers, path in ((("10.0.0.1", 1), {}, "/crm"), (("10.0.0.1", 1), J, "/crm"), (("10.0.0.2", 1), P, "/crm"),
                                  (("10.0.0.2", 1), J, "/crm"), (("10.0.0.2", 1), J, "/portail/station"), (("10.0.0.1", 1), P, "/jarvis/resume"),
                                  (("10.0.0.9", 1), P, "/portail/resume")):
        assert TestClient(built, client=client, headers=headers).get(path).status_code == 401
    assert server.seen == []


def test_toutes_les_adresses_passent_sous_crm(portal):
    for path in ("/crm", *(f"/crm/static/dbv/{f}" for f in ("app.js", "work.js", "reviews.js", "voice.js", "sw.js", "app.css", "manifest.json")), "/crm/static/auth.js"):
        r = portal.get(path)
        assert r.status_code == 200, path
        assert not re.search(r"""["'`(]/(static|api)/""", r.text), path
        assert "set-cookie" not in r.headers
    assert '"scope": "/crm"' in portal.get("/crm/static/dbv/manifest.json").text
    assert "'/crm#avis'" in portal.get("/crm/static/dbv/sw.js").text


def test_la_cle_du_serveur_ne_sort_pas(portal, server):
    js = portal.get("/crm/static/auth.js").text
    assert "DBV_ONLINE" in js and "DBV_RETOUR" in js and "'Bearer ' + token" not in js
    assert SECRET not in js
    r = portal.post("/crm/api/dbv/tasks/abc/approve", json={}, headers={"cookie": "session=portail", "x-autre": "1"})
    method, path, headers, _ = server.seen[-1]
    assert (r.status_code, method, path) == (200, "POST", "/api/dbv/tasks/abc/approve")
    assert headers["authorization"] == f"Bearer {SECRET}" and headers["host"] == "127.0.0.1:5555" and headers["origin"] == pont.UPSTREAM
    assert "cookie" not in headers and "x-autre" not in headers and SECRET not in r.text


@pytest.mark.parametrize("method,path", [
    ("GET", "/crm/api/settings"), ("POST", "/crm/api/keys"), ("GET", "/crm/api/dbv/../settings"), ("GET", "/crm/api/dbv/%2e%2e/settings"),
    ("GET", "/crm/api/dbv/x%2fy"), ("POST", "/crm/api/pane/redeem"), ("GET", "/crm/static/app.js"), ("GET", "/crm/static/dbv/../auth.js/x"),
    ("POST", "/crm/api/sending/autre"), ("GET", "/crm/api/outbox")])
def test_rien_d_autre_que_le_crm(portal, server, method, path):
    assert portal.request(method, path).status_code in (404, 405)
    assert not [s for s in server.seen if "dbv/" not in s[1]]


def test_une_demande_a_la_station_n_est_remise_qu_une_fois(app, portal):
    helper = TestClient(portal.app, client=("10.0.0.2", 1), headers=J)
    assert portal.post("/portail/station", json={"type": "effacer"}).status_code == 409
    assert portal.post("/portail/station", json={"type": "message", "project": "../x", "text": "a"}).status_code == 409
    assert portal.post("/portail/station", json={"type": "nouveau", "text": " "}).status_code == 409
    oid = portal.post("/portail/station", json={"type": "nouveau", "text": "Un site"}).json()["id"]
    got = helper.post("/jarvis/liaison", json={"state": {"station": {"on": True}}}).json()["orders"]
    assert got == [{"id": oid, "type": "nouveau", "project": "", "text": "Un site"}]
    assert helper.post("/jarvis/liaison", json={}).json()["orders"] == []
    assert portal.get("/portail/station").json()["orders"][0]["status"] == "remise"
    helper.post("/jarvis/liaison", json={"answers": [{"id": oid, "ok": True, "text": "Confié"}]})
    view = portal.get("/portail/station").json()
    assert view["orders"][0]["status"] == "faite" and view["orders"][0]["answer"] == "Confié"
    assert view["station"] == {"on": True} and view["fresh"] is True


def test_une_demande_sans_reponse_est_donnee_pour_perdue(portal, monkeypatch):
    portal.post("/portail/station", json={"type": "nouveau", "text": "Un site"})
    TestClient(portal.app, client=("10.0.0.2", 1), headers=J).post("/jarvis/liaison", json={})
    later = pont.time.time() + pont.ORDER_SECONDS + 1
    monkeypatch.setattr(pont.time, "time", lambda: later)
    view = portal.get("/portail/station").json()
    assert view["orders"][0]["status"] == "perdue" and view["fresh"] is False


def test_l_assistant_note_mais_ne_valide_pas(app, server):
    helper = TestClient(app(), client=("10.0.0.2", 1), headers=J)
    server.answers["/api/dbv/people/p1"] = {"person": {"company": "Acme"}, "tasks": [{"id": "t1"}]}
    for sent, path, body in (({"statut": "stop"}, "/api/dbv/people/p1/oppose", {"note": ""}), ({"statut": "refus"}, "/api/dbv/people/p1", {"status": "non_interesse"}),
                             ({"statut": "repondu", "note": "ok"}, "/api/dbv/people/p1/replied", {"note": "ok"}),
                             ({"statut": "reporter", "date": "2027-02-01"}, "/api/dbv/tasks/t1/postpone", {"on": "2027-02-01"})):
        assert helper.post("/jarvis/statut", json={"id": "p1", **sent}).json() == {"organisation": "Acme"}
        assert server.seen[-1][1] == path and json.loads(server.seen[-1][3]) == body
    assert helper.post("/jarvis/statut", json={"id": "p1", "statut": "envoyer"}).status_code == 409
    assert helper.post("/jarvis/statut", json={"id": "../../x", "statut": "stop"}).status_code == 409
    assert not [s for s in server.seen if "approve" in s[1] or "/sending" in s[1]]


def test_un_refus_du_crm_garde_son_message(portal):
    r = portal.post("/portail/projets/refus/note", json={"text": "x"})
    assert r.status_code == 409 and r.json() == {"error": "Refus du CRM."}


def test_les_jetons_ne_sont_crees_qu_une_fois(tmp_path, monkeypatch):
    import sellbird.paths
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(sellbird.paths, "PROJECT_ROOT", tmp_path)
    assert pont.main(["init", "10.0.0.1", "10.0.0.2"]) == 0
    first = (tmp_path / "data" / "pont.json").read_text()
    assert (tmp_path / "data" / "pont.json").stat().st_mode & 0o777 == 0o600
    assert pont.main(["init", "10.0.0.1", "10.0.0.2"]) == 1 and (tmp_path / "data" / "pont.json").read_text() == first
