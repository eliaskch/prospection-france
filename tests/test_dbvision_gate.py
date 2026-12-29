"""La porte en ligne : rien sans clé d'accès, rien depuis un autre site, jamais la clé du serveur au navigateur."""

import base64
import hashlib
import json
import os

import httpx
import pytest
from starlette.testclient import TestClient

webauthn = pytest.importorskip("webauthn")
import cbor2  # noqa: E402
from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

from dbvision import gate  # noqa: E402

DOMAIN = "crm.example.test"
ORIGIN = f"https://{DOMAIN}"
SECRET = "jeton-du-serveur"


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class Device:
    """Un Touch ID de test."""

    def __init__(self):
        self.key, self.id = ec.generate_private_key(ec.SECP256R1()), os.urandom(16)

    def client(self, kind, challenge, origin):
        return json.dumps({"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": False}).encode()

    def data(self, flags):
        return hashlib.sha256(DOMAIN.encode()).digest() + bytes([flags]) + bytes(4)

    def create(self, options, origin=ORIGIN):
        n = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})
        auth = self.data(0x45) + bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cose
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key", "clientExtensionResults": {}, "response": {
            "clientDataJSON": b64(self.client("webauthn.create", options["challenge"], origin)),
            "attestationObject": b64(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth}))}}

    def sign(self, options, origin=ORIGIN, flags=0x05):
        client, auth = self.client("webauthn.get", options["challenge"], origin), self.data(flags)
        sig = self.key.sign(auth + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key", "clientExtensionResults": {}, "response": {
            "clientDataJSON": b64(client), "authenticatorData": b64(auth), "signature": b64(sig)}}


@pytest.fixture
def door(tmp_path):
    (tmp_path / "dashboard-token").write_text(SECRET)
    seen = []

    def upstream(request):
        seen.append(request)
        return httpx.Response(200, json={"path": request.url.raw_path.decode()}, headers={"x-secret": SECRET})
    with TestClient(gate.build(DOMAIN, tmp_path, httpx.MockTransport(upstream)), base_url=ORIGIN, follow_redirects=False) as c:
        c.seen, c.vault = seen, gate.Vault(tmp_path / "connexion.json")
        yield c


def post(c, path, body=None, origin=ORIGIN):
    return c.post(path, json=body or {}, headers={"origin": origin} if origin else {})


def enroll(c, device, code=None):
    code = code or c.vault.new_code()
    o = post(c, "/connexion/ajout/options", {"code": code})
    return post(c, "/connexion/ajout", {"code": code, "credential": device.create(o.json())}), code


def test_closed_without_a_session(door):
    assert door.get("/").headers["location"] == "/connexion"
    for path in ("/api/dbv/day", "/api/instance", "/static/app.js", "/static/auth.js", "/connexion/../api/dbv/day"):
        assert door.get(path).status_code == 401, path
    assert post(door, "/api/dbv/config").status_code == 401
    assert door.get("/api/dbv/day", headers={"authorization": f"Bearer {SECRET}"}).status_code == 401
    assert not door.seen
    page = door.get("/connexion")
    assert page.status_code == 200 and "script-src 'self'" in page.headers["content-security-policy"]


def test_enroll_login_and_leave(door):
    mac = Device()
    done, code = enroll(door, mac)
    cookie = done.headers["set-cookie"].lower()
    assert done.status_code == 200 and all(x in cookie for x in ("__host-dbv", "httponly", "secure", "samesite=lax"))
    assert post(door, "/connexion/ajout/options", {"code": code}).status_code == 403      # le lien ne sert qu'une fois
    r = door.get("/api/dbv/people?q=a%20b", headers={"authorization": "Bearer faux", "x-forwarded-for": "1.2.3.4"})
    assert r.json()["path"] == "/api/dbv/people?q=a%20b"
    sent = door.seen[-1].headers
    assert sent["authorization"] == f"Bearer {SECRET}" and sent["host"] == "127.0.0.1:5555" and "cookie" not in sent
    assert SECRET not in str(r.headers) + r.text + door.get("/static/auth.js").text
    assert post(door, "/deconnexion").status_code == 200
    door.cookies.clear()
    assert door.get("/api/dbv/day").status_code == 401

    o = post(door, "/connexion/options").json()
    answer = mac.sign(o)
    assert post(door, "/connexion/verifier", answer).status_code == 200
    assert door.get("/api/dbv/day").status_code == 200
    assert post(door, "/connexion/verifier", answer).status_code == 401   # rejouer la même réponse échoue


def test_stolen_or_forged_answers_are_refused(door):
    mac = Device()
    enroll(door, mac)
    door.cookies.clear()
    fresh = lambda: post(door, "/connexion/options").json()  # noqa: E731
    stranger = Device()
    stranger.id = mac.id
    bad = [stranger.sign(fresh()), mac.sign(fresh(), origin="https://faux.example"), mac.sign(fresh(), flags=0x01),
           mac.sign({"challenge": b64(os.urandom(32))}), Device().sign(fresh()), {}, {"response": None}]
    assert [post(door, "/connexion/verifier", x).status_code for x in bad] == [401] * len(bad)
    assert door.get("/api/dbv/day").status_code == 401


def test_other_sites_cannot_act(door):
    enroll(door, Device())
    assert post(door, "/api/dbv/config", origin="https://faux.example").status_code == 403
    assert post(door, "/api/dbv/config", origin=None).status_code == 403
    assert door.get("/api/dbv/day", headers={"host": "faux.example"}).status_code == 400
    assert post(door, "/api/dbv/config").status_code == 200
    assert door.seen[-1].headers["origin"] == "http://127.0.0.1:5555"


def test_codes_and_sessions_expire(door, monkeypatch):
    code = door.vault.new_code()
    now = gate.time.time()
    monkeypatch.setattr(gate.time, "time", lambda: now + gate.CODE_SECONDS + 1)
    assert post(door, "/connexion/ajout/options", {"code": code}).status_code == 403
    assert post(door, "/connexion/ajout/options", {"code": ""}).status_code == 403
    enroll(door, Device())
    monkeypatch.setattr(gate.time, "time", lambda: now + gate.SESSION_SECONDS + 9999)
    assert door.get("/api/dbv/day").status_code == 401
    raw = door.vault.path.read_text()
    assert code not in raw and oct(door.vault.path.stat().st_mode)[-3:] == "600"


def test_reset_signs_everyone_out(door):
    enroll(door, Device())
    door.vault.reset()
    assert door.get("/api/dbv/day").status_code == 401
