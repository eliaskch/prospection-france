"""Événements, partenaires, recherche automatique, accès de Claude."""

from datetime import date, timedelta

import httpx
import pytest

from dbvision import agent, auto
from dbvision import store as st
from dbvision.store import Refused
from tests.test_dbvision import add, clock, no_settings, s  # noqa: F401  (fixtures)

pytestmark = pytest.mark.asyncio


async def test_event_dates_windows_and_duplicates(s):
    e = await s.save_event("", {"name": "Salon Exemple 2027", "starts_on": "2027-04-20", "ends_on": "2027-04-22"})
    opened = {w["role"]: w["open"] for w in e["windows"]}
    assert opened == {"organisateur": True, "lieu": True, "agence": True, "sponsor": True, "exposant": False}
    with pytest.raises(Refused):
        await s.save_event("", {"name": "salon exemple, 12e édition"})
    with pytest.raises(Refused):
        await s.save_event("", {"name": "Autre", "starts_on": "2027-05-02", "ends_on": "2027-05-01"})
    other = await s.save_event("", {"name": "Congrès Exemple"})
    assert other["state"] == "sans_date"
    p = await add(s)
    for eid in (e["id"], other["id"], e["id"]):
        await s.link_event(eid, p["id"], "exposant")
    assert [len(x["links"]) for x in await s.events()] == [1, 1]
    assert (await s.person(p["id"]))["event"] == "Salon Exemple 2027"


async def test_partner_commission_on_collected_only(s):
    p = await s.save_partner("", {"name": "Partenaire Exemple"})
    assert p["commission_pct"] == 10
    o = await s.save_opp("", {"company": "Client", "partner": "partenaire exemple", "stage": "signe", "signed": 5000})
    assert o["commission_pct"] == 10
    assert (await s.partners())[0]["due"] == 0
    await s.save_opp(o["id"], {"invoiced": 5000, "collected": 2000})
    assert (await s.partners())[0]["left"] == 200
    with pytest.raises(Refused):
        await s.pay_partner(p["id"], 201, "", "")
    assert (await s.pay_partner(p["id"], 150, "", ""))["left"] == 50
    await s.save_partner(p["id"], {"name": "Nouveau Nom"})
    assert (await s.partners())[0]["left"] == 50


async def test_forget_erases_the_person_but_keeps_the_opposition(s):
    p = await add(s)
    await s.day()
    await s.oppose(p["id"], "")
    await s.forget(p["id"])
    with pytest.raises(Refused):
        await s.person(p["id"])
    dump = ""
    async with s.db() as db:
        names = [r[0] for r in await (await db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")).fetchall()]
        for name in names:
            if name != "suppressions":
                dump += str([tuple(r) for r in await (await db.execute(f'SELECT * FROM "{name}"')).fetchall()])
    assert "contact@societe1.example" not in dump and "Nom1" not in dump
    with pytest.raises(Refused, match="opposée"):
        await add(s)


# ── Recherche ──

SITE = """<html><title>Agence Exemple</title><body><a href="/contact">Contact</a><script>var a="piege@agence.example"</script></body></html>"""
CONTACT = """<html><body>Agence Exemple. Direction : Camille Durand, directrice de production.
<a href="mailto:contact@agence.example">Écrire</a> Tél. 01 23 45 67 89</body></html>"""
SALON = """<html><title>Salon Test</title><body>Salon Test, du 20 au 22 avril 2027 à Lyon. Exposants : Stand Modele</body></html>"""
STAND = """<html><title>Stand Modele</title><body><a href="mailto:info@stand-modele.example">Contact</a></body></html>"""


def reader(extra=None):
    pages = {"https://agence.example/": SITE, "https://agence.example/contact": CONTACT, "https://salon.example/": SALON,
             "https://stand-modele.example/": STAND, "https://ferme.example/robots.txt": "User-agent: *\nDisallow: /",
             "https://ferme.example/": SITE, **(extra or {})}

    def serve(request):
        url = str(request.url)
        return httpx.Response(200, html=pages[url]) if url in pages else httpx.Response(404)
    return auto.Reader(httpx.AsyncClient(transport=httpx.MockTransport(serve), follow_redirects=True))


CLAIM = {"company": "Agence Exemple", "website": "https://agence.example/", "city": "Lyon", "email": "contact@agence.example", "phone": "+33 1 23 45 67 89",
         "first_name": "Camille", "last_name": "Durand", "title": "Directrice de production", "contact_page": "https://agence.example/contact"}


async def test_only_what_is_read_on_the_official_site_is_kept(clock):
    async with reader() as r:
        out, _ = await auto.check_company(CLAIM, r)
        assert (out["email"], out["first_name"], out["source_url"]) == ("contact@agence.example", "Camille", "https://agence.example/contact")
        out, _ = await auto.check_company({**CLAIM, "email": "camille.durand@agence.example", "first_name": "Alix", "phone": "06 00 00 00 00"}, r)
        assert out["email"] == "contact@agence.example" and out["phone"] == "01 23 45 67 89" and "first_name" not in out
        for bad in ({"website": "https://fr.linkedin.com/company/x"}, {"website": "https://ferme.example/"}, {"company": "Zorglub"},
                    {"website": "https://absent.example/"}, {"company": None}, {"website": "javascript:alert(1)"}):
            assert (await auto.check_company({**CLAIM, **bad}, r))[0] is None, bad


@pytest.mark.parametrize("text,ok", [
    ("Du 20 au 22 avril 2027", True), ("20-22 April 2027", True), ("April 20-22, 2027", True), ("20/04/2027", True), ("mardi 20 avril 2027", True),
    ("20 avril 2026", False), ("2 avril 2027", False), ("20 mai 2027", False), ("Avril 2027", False)])
async def test_dates_must_be_written(text, ok):
    assert auto.date_written(text, date(2027, 4, 20)) is ok


async def test_event_needs_its_date_on_the_official_site(clock):
    item = {"name": "Salon Test 2027", "site": "https://salon.example/", "starts_on": "2027-04-20", "ends_on": "2027-04-22", "date_page": "https://salon.example/"}
    async with reader() as r:
        out, _ = await auto.check_event(item, r)
        assert (out["name"], out["ends_on"]) == ("Salon Test", "2027-04-22")
        for bad in ({"starts_on": "2027-04-21"}, {"starts_on": "2026-04-20"}, {"name": "Autre Congrès"}, {"site": "https://10times.com/x"}):
            assert (await auto.check_event({**item, **bad}, r))[0] is None, bad


async def test_a_night_fills_the_base_without_sending_anything(s):
    prompts = []

    async def ask(prompt):
        prompts.append(prompt)
        if "salons professionnels, congrès" in prompt:
            return {"events": [{"name": "Salon Test", "site": "https://salon.example/", "starts_on": "2027-04-20", "ends_on": "2027-04-22"}]}
        return {"companies": [CLAIM, CLAIM, "bruit", {"company": "Inventée", "website": "https://absent.example/"}]}
    out = await auto.work(s, await auto.begin(s), ask, reader())
    assert (out["prospects"], out["events"], out["error"]) == (1, 1, "") and out["searches"] == 5
    p = (await s.people())[0]
    assert p["source"] == "dbvision_auto" and p["status"] != "contacte"
    assert (await s.rows("SELECT COUNT(*) AS n FROM dbv_log"))[0]["n"] == 0
    assert (await s.rows("SELECT COUNT(*) AS n FROM outbox"))[0]["n"] == 0
    # L'exposant est gardé seulement s'il est sur la liste officielle.
    event = (await s.events())[0]
    job = {"kind": "exhibitors", "event": event}
    item = {"company": "Stand Modele", "website": "https://stand-modele.example/", "role": "exposant", "list_page": "https://salon.example/"}
    async with reader() as r:
        assert await auto.save_company(s, {**item, "list_page": "https://agence.example/"}, job, r)
        assert await auto.save_company(s, item, job, r) == ""
    assert (await s.events())[0]["links"][0]["company"] == "Stand Modele"


async def test_opposition_is_never_added_again(s):
    p = await s.save_person("", {"company": "Agence Exemple", "website": "agence.example", "email": "contact@agence.example", "category": "agence_evenementielle"})
    await s.oppose(p["id"], "")
    await s.forget(p["id"])
    async with reader() as r:
        await auto.save_company(s, CLAIM, {"kind": "companies", "category": "agence_evenementielle"}, r)
    day = await s.day()
    assert not day["emails"]


async def test_searches_stop_and_are_capped(s):
    async def refused(prompt):
        raise auto.Stopped("Antigravity n'est pas connecté au serveur.")
    rid = await auto.begin(s)
    with pytest.raises(Refused):
        await auto.begin(s)
    assert "connecté" in (await auto.work(s, rid, refused, reader()))["error"]

    async def nothing(prompt):
        return {}
    total = 1
    for _ in range(3):
        total += (await auto.work(s, await auto.begin(s), nothing, reader()))["searches"]
    assert total == 10


async def test_the_answer_is_parsed_safely(monkeypatch):
    from types import SimpleNamespace

    from dbvision import ia
    from sellbird import antigravity, config
    assert ia.read_json('Voici {"events": []}') == {"events": []}
    assert ia.read_json("rien") == ia.read_json("{cassé}") == ia.read_json("") == {}
    engine = SimpleNamespace(brain=SimpleNamespace(provider="claude", model=""))
    monkeypatch.setattr(config, "load_config", lambda: engine)
    with pytest.raises(auto.Stopped, match="Antigravity"):
        await ia.search("x")
    engine.brain.provider = "antigravity"
    for kind, stops in (("auth", True), ("usage_limit", True), ("timeout", False)):
        async def run(self, prompt, seconds, skip_if=None, search=False, kind=kind):
            assert search
            raise antigravity.AntigravityError("x", kind)
        monkeypatch.setattr(antigravity.AntigravityClient, "run", run)
        if stops:
            with pytest.raises(auto.Stopped):
                await ia.search("x")
        else:
            assert await ia.search("x") == {}


async def test_past_event_is_searched_again(s, clock):
    e = await s.save_event("", {"name": "Salon Test", "site": "https://salon.example/", "starts_on": "2027-01-12"})
    clock.day += timedelta(days=30)
    work = await auto.jobs(s, await s.config())
    assert work[0]["kind"] == "recheck" and work[0]["events"][0]["id"] == e["id"]


async def test_claude_cannot_confirm_a_send_pay_or_erase():
    import re
    allowed = lambda m, p: any(m == x and re.fullmatch(r, p) for x, r in agent.ROUTES)  # noqa: E731
    assert allowed("GET", "/api/dbv/day") and allowed("POST", "/api/dbv/tasks/a1/edit")
    for path in ("tasks/a/approve", "tasks/a/unapprove", "tasks/a/sent", "tasks/a/call", "tasks/a/done", "people/a", "people/a/oppose", "people/a/forget", "people/a/replied", "partners/a",
                 "partners/a/paid", "events/a/unlink", "config", "texts", "undo/a", "companies/a"):
        assert not allowed("POST", "/api/dbv/" + path), path
    assert not allowed("GET", "/api/dbv/export/prospects.csv")
    assert st.today() is not None


async def test_the_night_command_runs(tmp_path, monkeypatch, capsys):
    from sellbird import paths

    async def refused(prompt):
        raise auto.Stopped("Antigravity n'est pas connecté au serveur.")
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(auto.work, "__defaults__", (refused, reader()))
    assert await auto.main() == 0 and "désactivée" in capsys.readouterr().out   # éteinte tant qu'Elias ne l'allume pas
    await st.Store(str(tmp_path / "data" / "sellbird.db")).save_config({"auto_on": "1"})
    assert await auto.main() == 1
    assert "connecté" in capsys.readouterr().out and (tmp_path / "data" / "sellbird.db").exists()


async def test_congress_organisers_are_searched_first_and_linked(s):
    work = await auto.jobs(s, await s.config())
    assert [j["kind"] for j in work[:3]] == ["congress"] * 3 and len({j["theme"] for j in work[:3]}) == 3
    org = "<html><title>Société Savante Exemple</title><body>Notre congrès : Congrès Test. <a href='mailto:secretariat@savante.example'>Écrire</a></body></html>"
    cong = "<html><title>Congrès Test</title><body>Congrès Test, du 20 au 22 avril 2027 à Lyon</body></html>"
    item = {"company": "Société Savante Exemple", "website": "https://savante.example/", "email": "secretariat@savante.example", "event_name": "Congrès Test 2027",
            "event_site": "https://congres.example/", "event_date_page": "https://congres.example/", "event_starts_on": "2027-04-20", "event_ends_on": "2027-04-22"}
    job = {"kind": "congress", "category": "organisateur", "theme": "santé"}
    async with reader({"https://savante.example/": org, "https://congres.example/": cong}) as r:
        assert await auto.save_company(s, item, job, r) == ""
        # Rien ne relie cette agence au congrès : elle n'en devient pas l'organisatrice.
        assert await auto.save_company(s, {**CLAIM, **{k: v for k, v in item.items() if k.startswith("event")}}, job, r) == ""
    assert [x["company"] for x in (await s.events())[0]["links"]] == ["Société Savante Exemple"]
    p = next(p for p in await s.people() if p["event"])
    assert p["event"] == "Congrès Test" and "« Congrès Test »" in s.write(p, "initial", await s.config(), await s.texts())["body"]


async def test_personal_sentence_adds_nothing(s):
    p = {"company": "Agence Exemple", "context": "Convention 2026 réalisée pour Marque Test à Lyon", "event": ""}
    good = "J'ai vu que vous avez réalisé la convention 2026 de Marque Test à Lyon."
    assert auto.check_hook(good, p) == good
    for bad in ("J'ai vu que vous avez réalisé la convention 2027 de Marque Test.", "J'ai vu que vous avez réalisé une convention pour Concurrent à Lyon.",
                "Bravo pour la convention 2026 réalisée pour Marque Test à Lyon.", "Voyez https://x.example pour la convention 2026 de Marque Test.", "Trop court.", None, 3):
        assert auto.check_hook(bad, p) == "", bad
    a = await add(s, 1, context=p["context"], context_source="https://societe1.example", company="Agence Exemple")

    async def ask(prompt):
        return {"hooks": [{"id": 1, "sentence": good}, {"id": 9, "sentence": good}, "bruit"]}
    await auto.write_hooks(s, ask)
    assert (await s.person(a["id"]))["hook"] == good


async def test_phone_and_mailbox_must_be_usable(clock):
    for raw, country, ok in (("01 23 45 67 89", "France", True), ("+33 (0)1 23 45 67 89", "", True), ("0033123456789", "France", True), ("61 2 9422 0000", "France", False),
                             ("+61 2 9422 0000", "France", False), ("+352 12 34 56 78", "Luxembourg", True), ("61 2 9422 0000", "Belgique", False)):
        assert auto.usable_phone(raw, country) is ok, raw
    page = "<html><title>Agence Exemple</title><body><a href='mailto:presse-info@agence.example'>Presse</a></body></html>"
    async with reader({"https://agence.example/": page, "https://agence.example/contact": page}) as r:
        assert (await auto.check_company({**CLAIM, "email": "presse-info@agence.example", "phone": ""}, r))[0] is None
