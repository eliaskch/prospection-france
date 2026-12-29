"""Demandes d'avis : jamais envoyées par le logiciel, une par projet, une notification sans nom."""

import base64
import json
import stat
from datetime import date

import httpx
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from dbvision import agent, store
from dbvision import reviews as rev
from dbvision.store import Refused

PHONE = "https://web.push.apple.com/abc"


@pytest_asyncio.fixture
async def w(tmp_path):
    return await rev.Reviews(str(tmp_path / "t.db")).ready()


@pytest.fixture
def on(monkeypatch):
    def move(day):
        monkeypatch.setattr(store, "today", lambda: day)
    move(date(2027, 1, 6))
    return move


async def project(w, name="Film Démo"):
    return await w.create_project({"name": name, "company": "Société Démo", "contact": "Camille Démo", "signed": 1000})


@pytest.mark.asyncio
async def test_a_delivered_project_asks_once(w, on):
    p = await project(w)
    await w.save_project(p["id"], {"status": "developpement"})
    assert (await w.reviews())["items"] == []
    await w.save_project(p["id"], {"status": "livre"})
    r = (await w.reviews())["items"][0]
    # Le 9 est un samedi : on attend le lundi. Rien n'est supposé sur tu ou vous.
    assert (r["name"], r["project"], r["due_on"], r["tone"], r["due"]) == ("Camille Démo", "Film Démo", "2027-01-11", "", False)
    await w.save_project(p["id"], {"status": "validation"})   # livré par erreur
    assert (await w.reviews())["items"] == []
    await w.save_project(p["id"], {"status": "livre"})
    on(date(2027, 1, 11))
    assert (await w.reviews())["due"] == 1 == (await w.board())["reviews"]
    await w.review_action((await w.reviews())["items"][0]["id"], "sent")
    await w.save_project(p["id"], {"status": "cloture"})
    await w.save_project(p["id"], {"status": "livre"})
    got = await w.reviews()
    assert got["items"] == [] and len(got["sent"]) == 1
    assert any("avis" in x["text"] for x in (await w.project(p["id"]))["log"])


@pytest.mark.asyncio
async def test_can_be_turned_off_and_texts_are_kept_whole(w, on):
    cfg = await w.config()
    assert "avis" in cfg["review_tu"] and "http" not in cfg["review_tu"] + cfg["review_vous"]   # aucun lien inventé
    long = "é" * 1500
    assert (await w.save_config({"review_on": "0", "review_tu": long, "review_days": 10}))["review_tu"] == long
    with pytest.raises(Refused):
        await w.save_config({"review_vous": " "})
    with pytest.raises(Refused):
        await w.save_config({"review_days": 500})
    p = await project(w)
    await w.save_project(p["id"], {"status": "livre"})
    assert (await w.reviews())["items"] == []


@pytest.mark.asyncio
async def test_not_on_a_holiday(w, on):
    on(date(2026, 12, 29))
    p = await project(w)
    await w.save_project(p["id"], {"status": "livre"})
    assert (await w.reviews())["items"][0]["due_on"] == "2027-01-04"


@pytest.mark.asyncio
async def test_by_hand(w, on):
    r = await w.save_review("", {"name": "Client Démo", "due_on": "2027-01-20"})
    assert (await w.save_review(r["id"], {"tone": "tu"}))["tone"] == "tu"
    for bad in ({"tone": "toi"}, {"name": ""}, {"due_on": "demain"}):
        with pytest.raises(Refused):
            await w.save_review(r["id"], bad)
    with pytest.raises(Refused):
        await w.save_review("", {})
    with pytest.raises(Refused):
        await w.review_action(r["id"], "envoie")
    await w.review_action(r["id"], "drop")
    assert (await w.reviews())["items"] == []
    assert not any("review" in r or "push" in r for _, r in agent.ROUTES)   # Claude n'y touche pas


@pytest.mark.asyncio
async def test_one_signal_without_a_name(w, on, tmp_path):
    key, seen, answer = tmp_path / "n.pem", [], [201]

    def phone(request):
        seen.append(request)
        return httpx.Response(answer[0])
    async with httpx.AsyncClient(transport=httpx.MockTransport(phone)) as c:
        for i in range(3):
            await w.save_review("", {"name": f"Client {i}"})
        assert await w.remind(key, c) == 0 and seen == []   # aucun téléphone : on réessaiera
        await w.subscribe(PHONE)
        assert await w.remind(key, c) == 1 and await w.remind(key, c) == 0 and len(seen) == 1
        assert seen[0].content == b"" and "Client" not in str(await w.notice()) and "3 messages" in (await w.notice())["body"]
        answer[0] = 410
        await w.notify(key, c)
        assert await w.rows("SELECT * FROM dbv_push") == []
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    token, public = seen[0].headers["authorization"].removeprefix("vapid t=").split(", k=")
    raw = lambda x: base64.urlsafe_b64decode(x + "=" * (-len(x) % 4))   # noqa: E731
    head, claims, sig = token.split(".")
    assert json.loads(raw(claims))["aud"] == "https://web.push.apple.com" and public == rev.public_key(key)
    r, t = int.from_bytes(raw(sig)[:32], "big"), int.from_bytes(raw(sig)[32:], "big")
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw(public)).verify(
        encode_dss_signature(r, t), f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["http://web.push.apple.com/a", "https://127.0.0.1/a", "https://push.apple.com.example.com/a",
                                 "https://web.push.apple.com:8443/a", "https://a@web.push.apple.com/", "", "https://[::1"])
async def test_the_server_only_calls_push_services(w, url):
    with pytest.raises(Refused):
        await w.subscribe(url)


@pytest.mark.asyncio
async def test_forget_also_erases_the_request(w, on):
    p = await w.save_person("", {"company": "Société Démo", "first_name": "Camille", "email": "camille@example.com"})
    await w.put("dbv_reviews", {"name": "Camille Démo", "prospect_id": p["id"], "due_on": "2027-01-06"})
    await w.forget(p["id"])
    assert (await w.reviews())["items"] == []
