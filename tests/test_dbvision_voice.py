"""Le micro : ce qu'Elias dit est fait en entier ou pas du tout, et peut s'annuler."""

import re

import pytest

from dbvision import agent, voice
from dbvision.store import Refused
from tests.test_dbvision import add, clock, no_settings  # noqa: F401
from tests.test_dbvision_work import signed, w  # noqa: F401


def says(*actions, **more):
    async def ask(prompt):
        ask.prompt = prompt
        return {"actions": list(actions), **more}
    return ask


NEW = {"action": "creer_projet", "client": "Cave Exemple", "nom": "Site Cave Exemple", "du": 180}
EDIT = {"action": "ajouter_tache", "titre": "Préparer la maquette", "date": "2027-01-14", "projet": "nouveau"}


@pytest.mark.asyncio
async def test_a_new_client_who_owes_money_and_a_task(w):  # noqa: F811
    await w.todos()   # crée les tâches qui reviennent
    before = await voice.picture(w)
    r = await voice.listen(w, "nouveau client Cave Exemple, il me doit 180 euros", says(NEW, EDIT))
    p = (await w.projects())[0]
    assert (p["company"], p["signed"], p["collected"], p["payments"][0]["amount"], p["payments"][0]["paid_on"]) == ("Cave Exemple", 180, 0, 180, "")
    t = (await w.project(p["id"]))["todos"][0]
    assert (t["title"], t["due_on"]) == ("Préparer la maquette", "2027-01-14") and r["project"] == p["id"]
    assert "180 €" in r["done"][0] and "jeudi 14 janvier" in r["done"][1]
    await voice.undo(w, r["undo"])
    assert await voice.picture(w) == before
    with pytest.raises(Refused):
        await voice.undo(w, r["undo"])


@pytest.mark.asyncio
async def test_all_or_nothing(w):  # noqa: F811
    await w.todos()   # crée les tâches qui reviennent
    before = await voice.picture(w)
    for bad in ({"action": "ajouter_tache", "titre": ""}, {"action": "encaisser", "montant": 5}, {"action": "somme_due", "projet": "nouveau", "montant": 50},
                {"action": "date_projet", "projet": "nouveau", "type": "mise_en_ligne", "date": "bientôt"}, {"action": "terminer_tache", "tache": "inconnue"}, {"action": "rendez_vous"}):
        with pytest.raises(Refused, match="Rien n'a été enregistré"):
            await voice.listen(w, "une demande", says(NEW, bad))
        assert await voice.picture(w) == before, bad
    r = await voice.listen(w, "une demande", says(NEW, question="Quel client ?"))
    assert r["question"] and r["done"] == [] and await voice.picture(w) == before
    with pytest.raises(Refused):
        await voice.listen(w, "du bruit", says())
    assert (await voice.listen(w, "ouvre les projets", says(page="projets")))["page"] == "projets"
    assert (await voice.listen(w, "ouvre", says(page="https://x.example", reponse="Non")))["page"] == ""


@pytest.mark.asyncio
async def test_every_action(w):  # noqa: F811
    p, person = await w.create_project({"opp_id": (await signed(w))["id"]}), await add(w)
    t = await w.save_todo("", {"title": "Louer"})
    ask = says({"action": "modifier_projet", "projet": p["id"], "etape": "Développement", "adresse_du_site": "Lyon"},
               {"action": "date_projet", "projet": p["id"], "type": "maquette", "date": "2027-02-01"},
               {"action": "somme_due", "projet": p["id"], "montant": 1500, "date": "2027-02-10"},
               {"action": "note_projet", "projet": p["id"], "texte": "Prévoir un drone"},
               {"action": "reporter_tache", "tache": t["id"], "date": "2027-01-13"},
               {"action": "rendez_vous", "date_heure": "2027-01-12T10:00", "objet": "Repérage", "contact": person["id"]},
               {"action": "opportunite", "client": "Autre", "montant": 900}, {"action": "note_contact", "contact": person["id"], "texte": "Rappeler"})
    await w.todos()   # crée les tâches qui reviennent
    before = await voice.picture(w)
    r = await voice.listen(w, f"projet et {person['company']}", ask)
    assert len(r["done"]) == 8 and person["company"] in ask.prompt and p["id"] in ask.prompt
    now = await w.project(p["id"])
    assert (now["status"], now["location"], now["payments"][0]["amount"], now["collected"]) == ("developpement", "Lyon", 1500, 0)
    assert len(await w.meetings()) == 1 and len(await w.opps()) == 2
    await voice.undo(w, r["undo"])
    assert await voice.picture(w) == before


@pytest.mark.asyncio
async def test_undo_never_erases_later_work_nor_brings_back_a_forgotten_person(w):  # noqa: F811
    r = await voice.listen(w, "une demande", says(NEW))
    await w.save_project(r["project"], {"location": "Paris"})
    with pytest.raises(Refused):
        await voice.undo(w, r["undo"])
    person = await add(w)
    r = await voice.listen(w, "une note", says({"action": "note_contact", "contact": person["id"], "texte": "Rappeler"}))
    await w.forget(person["id"])
    with pytest.raises(Refused):
        await voice.undo(w, r["undo"])


def test_only_elias_uses_the_mic():
    assert not any(m == "POST" and re.fullmatch(r, "/api/dbv/" + x) for m, r in agent.ROUTES for x in ("mic", "mic/undo"))
