"""Projets, paiements, tâches : l'argent n'est compté qu'une fois et rien ne se perd."""

import re
from datetime import date

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dbvision import agent
from dbvision import store as st
from dbvision.store import Refused, Store
from dbvision.work import Work, due_period
from tests.test_dbvision import add, clock, no_settings  # noqa: F401


@pytest_asyncio.fixture
async def w(tmp_path, clock):  # noqa: F811
    return await Work(str(tmp_path / "w.db")).ready()


async def signed(w, amount=4000, **more):
    o = await w.save_opp("", {"company": "Client", "service": "Site vitrine", "event": "Salon Démo", "notes": "Aime le noir et blanc", **more})
    return await w.save_opp(o["id"], {"stage": "signe", "signed": amount})


@pytest.mark.asyncio
async def test_a_signed_deal_becomes_one_project_and_counts_once(w):
    p = await add(w)
    o = await w.save_opp("", {"prospect_id": p["id"], "partner": "Apporteur"})
    with pytest.raises(Refused):
        await w.create_project({"opp_id": o["id"]})   # pas encore signée
    await w.save_opp(o["id"], {"stage": "signe", "signed": 4000})
    a = await w.create_project({"opp_id": o["id"], "deposit": 1000, "deposit_on": "2027-01-20", "shoot_on": "2027-02-01"})
    b = await w.create_project({"opp_id": o["id"], "deposit": 1000})
    assert a["id"] == b["id"] and len(await w.projects()) == 1 and len(b["payments"]) == 1
    assert (a["ref"], a["company"], a["contact"], a["partner"], a["signed"]) == ("EK-2027-001", p["company"], p["name"], "Apporteur", 4000)
    board = await w.board()
    assert (board["signed_month"], board["signed_year"], board["collected_month"], board["active"]) == (4000, 4000, 0, 1)
    assert [(x["id"], x["dates"][0]["on_day"], x["left"]) for x in board["projects"]] == [(a["id"], "2027-02-01", 4000)]
    assert board["to_convert"] == [] and [x["type"] for x in board["line"] if x["type"] in ("payment", "date")] == ["payment", "date"]


@pytest.mark.asyncio
async def test_a_direct_project_counts_too(w):
    with pytest.raises(Refused):
        await w.create_project({"name": "Sans client"})
    with pytest.raises(Refused):
        await w.create_project({"company": "Client"})
    assert await w.opps() == []
    p = await w.create_project({"name": "Film", "company": "Client", "signed": "2 500"})
    await w.create_project({"name": "Sans prix", "company": "Autre"})
    assert (await w.board())["signed_year"] == 2500 and {o["stage"] for o in await w.opps()} == {"signe"}
    assert (await w.save_project(p["id"], {"signed": 3000}))["signed"] == 3000
    assert (await w.board())["signed_year"] == 3000


@pytest.mark.asyncio
async def test_payments_drive_the_totals(w, clock):  # noqa: F811
    p = await w.create_project({"opp_id": (await signed(w))["id"]})
    for bad in ({"amount": 5000}, {"amount": 0}, {"amount": 10, "paid_on": "2027-01-12"}, {"amount": 10, "id": "inconnu"}):
        with pytest.raises(Refused):
            await w.save_payment(p["id"], bad)
    p = await w.save_payment(p["id"], {"amount": 1000, "label": "Acompte", "due_on": "2027-01-11", "paid_on": "2027-01-11"})
    p = await w.save_payment(p["id"], {"amount": 3000, "label": "Solde", "due_on": "2027-01-15", "invoiced_on": "2027-01-11"})
    assert (p["invoiced"], p["collected"], p["left"]) == (4000, 1000, 3000)
    with pytest.raises(Refused):
        await w.save_project(p["id"], {"signed": 3500})
    o = await w.save_opp(p["opp_id"], {"collected": 9999, "invoiced": 9999, "notes": "ok"})   # l'opportunité ne peut pas les contredire
    assert o["collected"] == 1000
    clock.day = date(2027, 2, 1)
    late = [x for x in (await w.board())["line"] if x["type"] == "payment"]
    assert [(x["title"], x["late"]) for x in late] == [("Solde", True)]
    b = await w.board()
    assert (b["collected_month"], b["collected_year"]) == (0, 1000)
    p = await w.remove_payment(p["id"], {"id": p["payments"][0]["id"]})
    assert p["collected"] == 0


@pytest.mark.asyncio
async def test_totals_typed_before_the_project_are_kept(w):
    o = await signed(w)
    await w.save_opp(o["id"], {"invoiced": 2000, "collected": 500})
    p = await w.create_project({"opp_id": o["id"]})
    assert (p["invoiced"], p["collected"], len(p["payments"])) == (2000, 500, 2)
    await w.save_payment(p["id"], {"amount": 1000, "label": "Suite"})
    assert (await w.project(p["id"]))["collected"] == 500


@pytest.mark.asyncio
async def test_a_cancelled_project_leaves_the_revenue(w):
    p = await w.create_project({"opp_id": (await signed(w))["id"], "deposit": 1000, "deposit_on": "2027-01-12", "shoot_on": "2027-01-12"})
    await w.save_todo("", {"title": "Louer", "project_id": p["id"], "due_on": "2027-01-11"})
    with pytest.raises(Refused):
        await w.save_opp(p["opp_id"], {"stage": "perdu"})
    await w.save_project(p["id"], {"status": "annule"})
    b = await w.board()
    assert (b["signed_year"], b["active"]) == (0, 0) and not [x for x in b["line"] if x["type"] != "meeting" and x["title"] != "Vérifier les paiements attendus"
                                                               and x["title"] in ("Acompte", "Mise en ligne", "Louer")]
    await w.save_project(p["id"], {"status": "developpement"})
    assert (await w.board())["signed_year"] == 4000


@pytest.mark.asyncio
async def test_margin_is_shared_with_the_deal(w):
    p = await w.create_project({"opp_id": (await signed(w))["id"]})
    p = await w.save_project(p["id"], {"planned": {"sous_traitance": 2000}, "hours_planned": 20})
    assert p["money"]["planned"]["direct"] == 2000 and p["money"]["planned"]["level"] == "alerte"
    b = await w.board()
    assert b["margin_planned"] == p["money"]["planned"]["economic"] and b["margin_real_count"] == 0


@pytest.mark.asyncio
async def test_dates_and_lists(w):
    p = await w.create_project({"name": "Film", "company": "Client"})
    other = await w.create_project({"name": "Autre", "company": "Client"})
    p = await w.save_date(p["id"], {"kind": "mise_en_ligne", "on_day": "2027-03-02", "at_time": "08:30"})
    p = await w.save_date(p["id"], {"kind": "mise_en_ligne", "on_day": "2027-03-01"})
    first = p["dates"][0]
    assert first["on_day"] == "2027-03-01" and p["next"]["id"] == first["id"]
    with pytest.raises(Refused):
        await w.date_action(other["id"], {"id": first["id"], "do": "remove"})
    assert (await w.date_action(p["id"], {"id": first["id"], "do": "toggle"}))["next"]["on_day"] == "2027-03-02"
    for bad in ({"kind": "x", "on_day": "2027-03-01"}, {"kind": "autre"}, {"kind": "autre", "on_day": "2027-03-01", "at_time": "25:00"}):
        with pytest.raises(Refused):
            await w.save_date(p["id"], bad)
    with pytest.raises(Refused):
        await w.list_action(p["id"], {"list": "liens", "do": "add", "text": "Piège", "url": "javascript:alert(1)"})
    p = await w.list_action(p["id"], {"list": "liens", "do": "add", "url": "drive.example/a"})
    assert p["lists"]["liens"][0]["url"] == "https://drive.example/a"
    p = await w.list_action(p["id"], {"list": "checklist", "do": "add", "text": "Batteries"})
    p = await w.list_action(p["id"], {"list": "checklist", "do": "toggle", "id": p["lists"]["checklist"][0]["id"]})
    assert p["lists"]["checklist"][0]["done"] == 1


@pytest.mark.asyncio
async def test_tasks_are_sorted_and_follow_ups_are_not_copied(w, clock):  # noqa: F811
    p = await add(w)
    await w.save_todo("", {"title": "Sans date"})
    await w.save_todo("", {"title": "Plus tard", "due_on": "2027-01-20"})
    await w.save_todo("", {"title": "Urgente", "due_on": "2027-01-11", "priority": "haute"})
    late = await w.save_todo("", {"title": "En retard", "due_on": "2027-01-04"})
    t = await w.day()
    assert (await w.todos())["batch"] == {"emails": 1, "calls": 0}   # un premier contact n'est pas une tâche
    await w.email_sent(t["emails"][0]["id"])
    clock.day = date(2027, 1, 14)
    items = (await w.todos())["items"]
    assert [x["title"] for x in items if x["source"] == "todo" and not x["routine"]] == ["En retard", "Urgente", "Plus tard", "Sans date"]
    calls = [x for x in items if x["source"] == "task"]
    assert [(x["title"], x["when"], x["prospect_id"]) for x in calls] == [("Appel", "aujourdhui", p["id"])]
    assert len(await w.rows("SELECT 1 FROM dbv_todos WHERE prospect_id != ''")) == 0
    await w.todo_action(late["id"], "done", {})
    assert (await w.todos())["done"][0]["title"] == "En retard"
    await w.todo_action(late["id"], "reopen", {})
    await w.todo_action(late["id"], "postpone", {"on": "2027-02-01"})
    for bad in ({"title": ""}, {"title": "x", "priority": "z"}, {"title": "x", "project_id": "z"}, {"title": "x", "due_on": "hier"}):
        with pytest.raises(Refused):
            await w.save_todo("", bad)


@pytest.mark.asyncio
async def test_routines_come_back_once(w, clock):  # noqa: F811
    async def mine():
        return [t for t in (await w.todos())["items"] if t.get("routine") == "paiements"]
    assert len(await mine()) == 1 and len(await mine()) == 1
    clock.day = date(2027, 1, 18)
    assert len(await mine()) == 1   # l'ancienne n'est pas faite : pas d'empilement
    await w.todo_action((await mine())[0]["id"], "done", {})
    clock.day = date(2027, 1, 25)
    again = await mine()
    assert len(again) == 1
    await w.todo_action(again[0]["id"], "done", {})
    assert await mine() == []
    clock.day = date(2027, 3, 1)
    assert due_period("mois", 28) == "2027-02-28" and due_period("mois", 1) == "2027-03-01" and due_period("semaine", 4) == "2027-02-26"
    await w.save_config({"routines": [{"key": "paiements", "title": "Vérifier", "rhythm": "semaine", "day": 0, "on": 0}, {"title": "", "day": 1}]})
    assert await mine() == [] and len((await w.config())["routines"]) == 1


@pytest.mark.asyncio
async def test_a_deleted_routine_never_comes_back(w, clock):  # noqa: F811
    for t in (await w.todos())["items"]:
        await w.todo_action(t["id"], "remove", {})
    clock.day = date(2027, 3, 1)
    assert (await w.todos())["items"] == [] and (await w.config())["routines"] == []


@pytest.mark.asyncio
async def test_steps_can_change_without_losing_a_project(w):
    rows = (await w.config())["project_statuses"]
    cfg = await w.save_config({"project_statuses": [["confirme", "Gagné"], *rows[1:], ["", "Archivé"]], "monthly_target": 9000})
    mine = cfg["project_statuses"][-1][0]
    assert cfg["project_statuses"][0] == ["confirme", "Gagné"] and cfg["monthly_target"] == 9000
    p = await w.create_project({"name": "Film", "company": "Client"})
    await w.save_project(p["id"], {"status": mine})
    with pytest.raises(Refused):
        await w.save_config({"project_statuses": rows})
    with pytest.raises(Refused):
        await w.save_config({"project_statuses": [["livre", ""], *[r for r in rows if r[0] != "livre"]]})


@pytest.mark.asyncio
async def test_meetings_search_and_forget(w):
    p = await add(w)
    await w.day()
    await w.save_meeting("", {"at": "2027-01-12T10:00", "note": "Banque"})
    await w.save_meeting("", {"at": "2027-01-12T09:00", "note": "Démo", "prospect_id": p["id"]})
    assert [m["person"] for m in await w.meetings()] == [p["company"], ""]
    assert not await w.rows("SELECT 1 FROM dbv_tasks WHERE status = 'open' AND kind IN ('email', 'call')")
    for bad in ({"at": "2027-01-10T10:00", "note": "x"}, {"at": "", "note": "x"}, {"at": "2027-01-12T10:00"}):
        with pytest.raises(Refused):
            await w.save_meeting("", bad)
    first = (await w.meetings())[0]
    await w.save_meeting(first["id"], {"at": "2027-01-13T09:00", "note": "Démo"})
    await w.cancel_meeting(first["id"])
    assert len(await w.meetings()) == 1 and len((await w.day())["meetings"]) == 1
    await w.save_todo("", {"title": "Écrire à l'équipe", "prospect_id": p["id"]})
    await w.create_project({"name": "Congrès à Évian", "company": "Client"})
    assert [x["type"] for x in await w.search("evian congres")] == ["project"] and [x["type"] for x in await w.search("equipe")] == ["todo"]
    assert [x["type"] for x in await w.search("societe 1")] == ["person"] and await w.search("a") == []
    await w.forget(p["id"])
    assert (await w.todos())["items"] and not await w.rows("SELECT 1 FROM dbv_todos WHERE prospect_id != ''")


@pytest.mark.asyncio
async def test_existing_data_is_kept(tmp_path, clock):  # noqa: F811
    path = str(tmp_path / "old.db")
    old = await Store(path).ready()
    p = await add(old)
    await old.save_opp("", {"company": "Client", "estimated": 100})
    for _ in range(2):
        new = await Work(path).ready()
    assert [x["id"] for x in await new.people()] == [p["id"]] and (await new.opps())[0]["project_id"] == ""


def test_routes_and_what_claude_may_do(monkeypatch, tmp_path):
    import sellbird.dashboard as dash
    from dbvision.routes import router
    monkeypatch.setattr(dash, "DB_PATH", tmp_path / "api.db")
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    p = c.post("/api/dbv/projects", json={"name": "Film", "company": "=cmd()", "signed": 100}).json()
    assert c.post(f"/api/dbv/projects/{p['id']}/payment", json={"amount": 100, "paid_on": st.today().isoformat()}).json()["collected"] == 100
    assert c.post(f"/api/dbv/projects/{p['id']}/rien", json={}).status_code == 404
    assert c.get("/api/dbv/projects/inconnu").status_code == 409
    assert c.get("/api/dbv/board").json()["collected_month"] == 100
    assert c.post("/api/dbv/search", json={"q": "film"}).json()[0]["id"] == p["id"]
    t = c.post("/api/dbv/todos", json={"title": "Test"}).json()
    assert c.post(f"/api/dbv/todos/{t['id']}/done", json={}).json() == {"ok": True} and c.post("/api/dbv/todos", json={}).status_code == 409
    assert "'=cmd()" in c.get("/api/dbv/export/projets.csv").text and "Test" in c.get("/api/dbv/export/taches.csv").text
    allowed = lambda m, x: any(m == a and re.fullmatch(r, "/api/dbv/" + x) for a, r in agent.ROUTES)  # noqa: E731
    assert allowed("GET", "projects/a") and allowed("POST", "todos") and allowed("POST", "projects/a/note")
    for x in ("opps", "opps/a", "voice/payment", "voice/costs", "meetings/a", "meetings/a/cancel", "projects", "projects/a", "projects/a/payment", "projects/a/date", "todos/a/done", "meetings"):
        assert not allowed("POST", x), x


def test_voice_asks_first_and_never_touches_payments(monkeypatch, tmp_path):
    import sellbird.dashboard as dash
    from dbvision.routes import router
    monkeypatch.setattr(dash, "DB_PATH", tmp_path / "voice.db")
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    say = lambda what, **b: c.post("/api/dbv/voice/" + what, json=b)  # noqa: E731
    film = {"name": "Film", "company": "Client", "signed": 1000}
    assert say("project", **film).json()["enregistre"] is False and say("project", **film, confirm="true").json()["enregistre"] is False
    assert c.get("/api/dbv/projects").json() == []
    for field in ("deposit", "deposit_on", "collected", "invoiced", "planned", "real"):
        assert say("project", **film, **{field: 1}, confirm=True).status_code == 403
        assert say("opp", company="Client", **{field: 1}).status_code == 403
        assert say("project-edit", id="a", **{field: 1}, confirm=True).status_code == 403
    p = say("project", **film, confirm=True).json()
    assert p["signed"] == 1000 and p["payments"] == []
    assert say("project-edit", id=p["id"], status="developpement", confirm=True).json()["status"] == "developpement"
    assert say("project-edit", id=p["id"], status="en ligne", confirm=True).json()["status"] == "livre"
    assert say("project-date", id=p["id"], kind="autre", on_day="2030-01-02", confirm=True).json()["dates"][0]["on_day"] == "2030-01-02"
    assert say("meeting", at="2030-01-02T10:00", note="Banque").json()["enregistre"] is False
    assert say("meeting", at="2030-01-02T10:00", note="Banque", confirm=True).status_code == 200
    m = c.get("/api/dbv/meetings").json()[0]
    assert say("meeting-cancel", id=m["id"], confirm=True).status_code == 200 and c.get("/api/dbv/meetings").json() == []
    assert say("opp", company="Autre", estimated=500).json()["estimated"] == 500 and say("payment").status_code == 404


@pytest.mark.asyncio
async def test_the_screen_only_moves_when_data_does(w):
    await add(w)
    await w.board(), await w.day()
    before = await w.pulse()
    await w.board(), await w.day(), await w.todos(), await w.projects()
    assert await w.pulse() == before   # lire ne redessine pas l'écran en boucle
    t = await w.save_todo("", {"title": "Nouvelle"})
    after = await w.pulse()
    await w.todo_action(t["id"], "done", {})
    assert len({before, after, await w.pulse()}) == 3
