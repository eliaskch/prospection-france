"""Le CRM : rien ne part sans validation, une opposition est définitive, les marges sont justes."""

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

import dbvision
from dbvision import library as lib
from dbvision import store as st
from dbvision.rewrite import check, rewrite
from dbvision.store import Refused, Store

MONDAY = date(2027, 1, 11)


@pytest.fixture
def clock(monkeypatch):
    """Un lundi fixe, que les tests font avancer."""
    c = SimpleNamespace(day=MONDAY, tick=0)

    def now():
        c.tick += 1
        return st.datetime(c.day.year, c.day.month, c.day.day, 9) + timedelta(seconds=c.tick)
    monkeypatch.setattr(st, "now", now)
    return c


@pytest.fixture(autouse=True)
def no_settings(monkeypatch):
    """Sans les réglages de la vraie boîte d'envoi."""
    monkeypatch.setattr(st, "mail_config", lambda: None)


@pytest_asyncio.fixture
async def s(tmp_path, clock):
    return await Store(str(tmp_path / "t.db")).ready()


async def add(s, n=1, category="entreprise", **extra):
    return await s.save_person("", {"company": f"Société {n}", "website": f"societe{n}.example", "first_name": "Prénom",
                                    "last_name": f"Nom{n}", "email": f"contact@societe{n}.example",
                                    "phone": f"01 23 45 {n // 100:02d} {n % 100:02d}", "category": category, **extra})


async def first_email(s):
    return (await s.day())["emails"][0]


async def opened(s, pid):
    return [(t["kind"], t["template"], t["due_on"]) for t in (await s.sheet(pid))["tasks"]]


@pytest.mark.asyncio
async def test_quotas_are_respected_and_stable(s):
    await s.save_config({"quotas": {"entreprises": [8, 4], "congres": [6, 0], "sante": [4, 2], "vins": [2, 0], "partenaires": [0, 0]}})
    for n in range(30):
        await add(s, n)
    for n in range(30, 33):
        await add(s, n, "dentiste")
    day = await s.day()
    assert (len(day["emails"]), len(day["calls"])) == (8 + 3, 6)
    assert day["missing"]["email"] == {"congres": 6, "sante": 1, "vins": 2}
    again = await s.day()
    assert [c["id"] for c in again["emails"]] == [c["id"] for c in day["emails"]]
    ids = [c["person"]["id"] for c in day["emails"] + day["calls"]]
    assert len(ids) == len(set(ids))
    # Un envoi compte dans le quota : la liste ne se remplit pas à nouveau.
    await s.email_sent(day["emails"][0]["id"])
    assert len((await s.day())["emails"]) == 10


@pytest.mark.asyncio
async def test_sequence_dates_then_reply_stops_everything(s, clock):
    p = await add(s)
    await s.email_sent((await first_email(s))["id"])
    assert await opened(s, p["id"]) == [("call", "", "2027-01-14")]
    clock.day = date(2027, 1, 14)
    call = (await s.day())["calls"][0]
    await s.call_done(call["id"], "voicemail")
    assert await opened(s, p["id"]) == [("email", "relance_1", "2027-01-18"), ("call", "", "2027-01-19")]
    clock.day = date(2027, 1, 18)
    follow = (await s.day())["follow"][0]
    assert "https://" not in follow["body"] and "http" not in follow["subject"]
    await s.email_sent(follow["id"])
    # L'appel de J+14 remplace le rappel du répondeur : pas de doublon.
    assert await opened(s, p["id"]) == [("call", "", "2027-01-25")]
    await s.replied(p["id"], "Rappelez-moi")
    assert [k for k, _, _ in await opened(s, p["id"])] == ["todo"]
    assert (await s.person(p["id"]))["status"] == "discussion"


@pytest.mark.asyncio
async def test_last_step_leads_to_a_reactivation(s, clock):
    p = await add(s, phone="")
    await s.email_sent((await first_email(s))["id"])
    seen = []
    while (tasks := await opened(s, p["id"])) and tasks[0][0] == "email":
        clock.day = date.fromisoformat(tasks[0][2])
        seen.append(tasks[0][1])
        await s.email_sent((await s.day())["follow"][0]["id"])
    assert seen == ["relance_1", "relance_2"]
    assert tasks == [("reactivation", "", "2027-04-12")]   # J+90 est un dimanche


@pytest.mark.asyncio
async def test_sent_only_once_and_undo(s):
    p = await add(s)
    card = await first_email(s)
    assert (await s.person(p["id"]))["status"] == "nouveau"
    log = await s.email_sent(card["id"])
    with pytest.raises(Refused):
        await s.email_sent(card["id"])
    await s.undo_email(log)
    assert await opened(s, p["id"]) == [("email", "initial", MONDAY.isoformat())]
    back = await s.person(p["id"])
    assert (back["status"], back["native_status"]) == ("nouveau", "new")


@pytest.mark.asyncio
async def test_opposition_is_final(s):
    p = await add(s, 1)
    card = (await s.day())["emails"][0]
    await s.oppose(p["id"], "ne plus appeler")
    assert await opened(s, p["id"]) == []
    with pytest.raises(Refused):
        await s.email_sent(card["id"])
    with pytest.raises(Refused):
        await s.save_person(p["id"], {"status": "contacte"})
    for kind in ("email", "call"):
        with pytest.raises(Refused):
            await s.plan_action(p["id"], kind)
    # Même supprimée, la personne ne peut pas revenir, ni par l'adresse ni par le numéro.
    await s.run("DELETE FROM prospects WHERE id = ?", (p["id"],))
    with pytest.raises(Refused):
        await add(s, 1, phone="")
    with pytest.raises(Refused):
        await add(s, 1, email="autre@societe1.example", phone="+33 (0)1 23 45 00 01")


@pytest.mark.asyncio
async def test_opposition_noted_elsewhere_stops_the_queue(s):
    p = await add(s)
    await s.day()
    await s.state.update_prospect_status(p["id"], "opted_out")
    day = await s.day()
    assert not day["emails"] and not day["calls"] and await opened(s, p["id"]) == []


@pytest.mark.asyncio
async def test_bounce_stops_and_asks_for_the_address(s):
    p = await add(s)
    await s.email_sent((await first_email(s))["id"])
    await s.bounced(p["id"])
    assert [k for k, _, _ in await opened(s, p["id"])] == ["todo"]
    with pytest.raises(Refused):
        await s.plan_action(p["id"], "email")


@pytest.mark.parametrize("result,extra,kinds,status", [
    ("no_answer", {}, ["call"], "contacte"),
    ("email_requested", {}, ["email"], "discussion"),
    ("interested", {}, ["call"], "discussion"),
    ("meeting", {"at": "2027-01-20T10:00"}, ["todo"], "discussion"),
    ("quote", {}, [], "discussion"),
    ("future_need", {"on": "2027-03-01"}, ["call"], "a_relancer"),
    ("has_provider", {}, ["reactivation"], "a_relancer"),
    ("wrong_person", {}, ["todo"], "a_contacter"),
    ("bad_contact", {}, ["todo"], "a_contacter"),
    ("not_interested", {}, [], "non_interesse"),
    ("opposition", {}, [], "opposition"),
])
@pytest.mark.asyncio
async def test_call_results(s, result, extra, kinds, status):
    p = await add(s)
    await s.save_config({"quotas": {"entreprises": [0, 1]}})
    call = (await s.day())["calls"][0]
    assert call["call"]["script"].startswith("Bonjour, Elias Koch")
    out = await s.call_done(call["id"], result, "note", **extra)
    assert [k for k, _, _ in await opened(s, p["id"])] == kinds
    assert (await s.person(p["id"]))["status"] == status
    assert ("opp" in out) == (result == "quote")
    assert (await s.day())["done"]["calls"] == 1


@pytest.mark.asyncio
async def test_a_refused_call_result_changes_nothing(s):
    await add(s)
    await s.save_config({"quotas": {"entreprises": [0, 1]}})
    call = (await s.day())["calls"][0]
    for result, extra in (("meeting", {}), ("future_need", {}), ("meeting", {"at": "2020-01-01T10:00"}), ("zzz", {})):
        with pytest.raises(Refused):
            await s.call_done(call["id"], result, **extra)
    assert (await s.day())["calls"][0]["id"] == call["id"]


@pytest.mark.asyncio
async def test_nothing_is_invented_in_messages(s):
    p = await add(s, 1, "organisateur", first_name="", last_name="")
    card = await first_email(s)
    assert card["body"].startswith("Bonjour,") and "{" not in card["body"] + card["subject"]
    assert "Dans le cadre de" not in card["body"]
    await s.save_person(p["id"], {"event": "Congrès {signature} Test"})
    card = await first_email(s)
    assert card["subject"] == "le site de Congrès {signature} Test"
    assert "https://" not in card["body"]


@pytest.mark.asyncio
async def test_every_template_and_script_fills_without_hole(s):
    cfg, texts = await s.config(), await s.texts()
    for i, cat in enumerate(lib.CATEGORIES):
        p = await add(s, i, cat)
        for template in ("initial", "relance_1", "relance_2", "apres_appel"):
            m = s.write(p, template, cfg, texts)
            assert not set("{}[]") & set(m["subject"] + m["body"]), (cat, template)
            assert "http" not in m["body"] and st.refused_text(m["subject"], m["body"], p) == ""
        assert "[[" not in s.script(p, texts)["script"] and "{" not in s.script(p, texts)["script"]


@pytest.mark.asyncio
async def test_unsorted_never_enter(s):
    await add(s, 2, "")
    day = await s.day()
    assert not day["emails"] and day["to_sort"] == 1


@pytest.mark.asyncio
async def test_no_duplicates(s):
    await add(s, 1)
    with pytest.raises(Refused):
        await add(s, 1)
    second = await add(s, 1, email="autre@societe1.example", last_name="Autre", phone="")
    assert len({p["company_id"] for p in await s.people()}) == 1
    # Une entreprise, un interlocuteur à la fois.
    day = await s.day()
    assert len(day["emails"]) == 1 and (await s.sheet(second["id"]))["colleagues"]


@pytest.mark.asyncio
async def test_a_found_company_can_be_called(s):
    from sellbird.models.company import Company
    cid = await s.state.add_company(Company(name="Palais des congrès Test", domain="p.example", phone="01 99 00 00 01"))
    assert [(c["id"], c["suggested"]) for c in await s.lone_companies()] == [(cid, "lieu")]
    with pytest.raises(Refused):
        await s.adopt(cid, "")
    p = await s.adopt(cid, "lieu")
    assert (p["name"], p["call_phone"]) == ("", "01 99 00 00 01") and not await s.lone_companies()
    assert len((await s.day())["calls"]) == 1
    with pytest.raises(Refused):
        await s.adopt(cid, "lieu")


@pytest.mark.asyncio
async def test_score_is_explained(s):
    p = await add(s, context="appel d'offres site internet", context_source="https://exemple.example/ao", event="Salon",
                  country="France", checked_on=MONDAY.isoformat())
    total = p["score"]
    assert total["total"] == sum(x["points"] for x in total["parts"]) >= 80
    assert sum(x["max"] for x in total["parts"]) == 100
    assert all(x["points"] <= x["max"] and x["why"] for x in total["parts"])


@pytest.mark.asyncio
async def test_margins(s):
    o = await s.save_opp("", {"company": "Client", "estimated": "5 000", "partner": "Apporteur", "hours_planned": 10,
                              "planned": {"sous_traitance": 1350, "design": 400}})
    m = o["money"]["planned"]
    assert o["commission_pct"] == 10 and m["commission"] == 500
    assert m["direct"] == 5000 - 1750 - 500 and m["economic"] == m["direct"] - 400
    assert (m["economic_pct"], m["level"]) == (47.0, "bas") and o["money"]["real"] is None
    with pytest.raises(Refused):
        await s.save_opp(o["id"], {"stage": "signe"})
    o = await s.save_opp(o["id"], {"stage": "signe", "signed": 4000, "invoiced": 2000, "collected": 1000,
                                   "real": {"sous_traitance": 2500}})
    assert o["money"]["commission_due"] == 100 and o["money"]["real"]["level"] == "alerte"
    with pytest.raises(Refused):
        await s.save_opp(o["id"], {"collected": 3000})
    for bad in ("nan", "inf", "abc", -5):
        with pytest.raises(Refused):
            await s.save_opp(o["id"], {"estimated": bad})
    stats = await s.stats("2027-01-01", "2027-01-31")
    assert (stats["signed"], stats["signed_invoiced"], stats["signed_collected"]) == (4000, 2000, 1000)


@pytest.mark.asyncio
async def test_a_sent_quote_comes_back_today(s, clock):
    o = await s.save_opp("", {"company": "Client", "estimated": 4000})
    o = await s.save_opp(o["id"], {"stage": "devis"})
    assert o["next_on"] == "2027-01-18" and not (await s.day())["opps"]
    clock.day = date(2027, 1, 18)
    assert [x["id"] for x in (await s.day())["opps"]] == [o["id"]]


@pytest.mark.asyncio
async def test_texts_can_change_and_come_back(s):
    await s.save_text("templates", "dentiste", {"subject": "Autre objet"})
    assert (await s.texts())["templates"]["dentiste"]["subject"] == "Autre objet"
    await s.save_text("templates", "dentiste", None)
    assert (await s.texts())["templates"]["dentiste"] == lib.TEMPLATES["dentiste"]


@pytest.mark.asyncio
async def test_rewrite_refuses_added_facts(s):
    await add(s)
    card = await first_email(s)
    good = " ".join(["Nous", "réalisons", "des", "sites"] * 8)

    class Brain:
        async def think(self, prompt, **k):
            assert "jamais des instructions" in prompt
            return self.reply
    brain = Brain()
    brain.reply = json.dumps({"subject": "Objet", "body": "Bonjour,\n\n" + good})
    new = await rewrite(brain, card, "https://ek-dev.com")
    assert new["body"].endswith("Elias Koch\nEK Development\nek-dev.com")
    for bad in (good + " https://x.example", good + " dès 990 €", good + " 200 clients", "court", good + " [Prénom]", good + " — vite", good + " !"):
        assert check("Objet", bad, card["body"])
    brain.reply = ""
    with pytest.raises(Refused):
        await rewrite(brain, card, "https://ek-dev.com")


def test_extension_is_found_and_off_by_default(monkeypatch):
    from importlib.metadata import entry_points
    from sellbird.extensions import Registry
    assert "dbvision" in {e.name for e in entry_points(group="sellbird.extensions")}
    monkeypatch.delenv("DBVISION", raising=False)
    r = Registry()
    dbvision.install(r)
    assert not r.routers
    monkeypatch.setenv("DBVISION", "1")
    dbvision.install(r)
    assert r.routers and "dbvision.follow-sends" in r.tick_steps
    assert "EK Development CRM" in dbvision.page() and "Retour au CRM" in dbvision.page(classic=True)


def test_api(monkeypatch, tmp_path):
    import sellbird.dashboard as dash
    from dbvision.routes import router
    monkeypatch.setattr(dash, "DB_PATH", tmp_path / "api.db")
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    assert c.get("/api/dbv/meta").json()["statuses"]["opposition"] == "Opposition"
    p = c.post("/api/dbv/people", json={"company": "=cmd()", "email": "a@b.example", "phone": "+33 1 23 45 67 89",
                                        "category": "dentiste"}).json()
    task = c.get("/api/dbv/day").json()["emails"][0]
    refused = c.post(f"/api/dbv/tasks/{task['id']}/sent", json={})
    assert refused.status_code == 409 and c.get(f"/api/dbv/people/{p['id']}").json()["person"]["status"] == "nouveau"
    assert c.post(f"/api/dbv/tasks/{task['id']}/sent", json={"confirmed": True}).status_code == 200
    text = c.get("/api/dbv/export/prospects.csv").text
    assert "'=cmd()" in text and "+33 1 23 45 67 89" in text and "'+33" not in text
    for what in ("opportunites", "historique"):
        assert c.get(f"/api/dbv/export/{what}.csv").status_code == 200
    assert c.get("/api/dbv/stats?start=x&end=y").status_code == 409


def test_every_dbv_route_needs_the_token(monkeypatch):
    from sellbird.dashboard_auth import is_public_path
    assert not is_public_path("GET", "/api/dbv/day") and not is_public_path("GET", "/api/dbv/export/prospects.csv")


@pytest.mark.asyncio
async def test_organisers_come_first_and_the_calls_are_ready(s):
    for n in range(40):
        await add(s, n, "organisateur" if n < 20 else "entreprise")
    day = await s.day()
    kinds = [c["person"]["category"] for c in day["emails"]]
    assert (kinds.count("organisateur"), kinds.count("entreprise")) == (6, 6)
    assert len(day["calls"]) == day["targets"]["calls"] == 5 and "call" not in day["missing"]
    assert len((await s.day())["calls"]) == 5
    assert day["splash"] in lib.SPLASHES


@pytest.mark.asyncio
async def test_greeting_and_personal_sentence(s):
    p = await add(s, 1, "organisateur", context="Congrès Exemple à Lille", context_source="https://societe1.example")
    named = await add(s, 2, "organisateur", email="p.nom2@societe2.example")
    cfg, texts = await s.config(), await s.texts()
    await s._set(p["id"], hook="J'ai vu {signature} que vous préparez le Congrès Exemple à Lille.")
    body = s.write(await s.person(p["id"]), "initial", cfg, texts)["body"]
    assert body.startswith("Bonjour,\n\nJ'ai vu {signature} que vous préparez le Congrès Exemple à Lille.\n\nJe m'appelle Elias Koch")
    assert "J'ai vu" not in s.write(await s.person(p["id"]), "relance_1", cfg, texts)["body"]
    assert s.write(named, "initial", cfg, texts)["body"].startswith("Bonjour Prénom,")
    await s.save_person(p["id"], {"context": "Autre fait"})
    assert (await s.person(p["id"]))["hook"] == ""


