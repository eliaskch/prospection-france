"""French trades, French websites and French drafts."""

import json
import sqlite3
from types import SimpleNamespace

import pytest

from sellbird.collectors.discover import SHARED_PAGE, DiscoveryQuery, OpenStreetMap, is_junk
from sellbird.collectors.profile import ProfileCollector, is_french_page, site_faults
from sellbird.config import WriterConfig, language_rule


@pytest.mark.parametrize("term, tag", [
    ("Boulangerie", "shop=bakery"), ("Pâtisserie", "shop=pastry"),
    ("cabinet dentaire", "amenity=dentist"), ("Médecin généraliste", "amenity=doctors"),
    ("avocat", "office=lawyer"), ("expert-comptable", "office=accountant"),
    ("plombier", "craft=plumber"), ("couvreur", "craft=roofer"),
    ("menuisier", "craft=carpenter"), ("électricien", "craft=electrician"),
    ("salon de coiffure", "shop=hairdresser"),
])
def test_french_trades_map_to_openstreetmap(term, tag):
    assert tag in OpenStreetMap()._tags(term)


@pytest.mark.parametrize("term", ["garage door repair", "software architecture", "consultants"])
def test_unmapped_terms_still_find_nothing(term):
    assert OpenStreetMap()._tags(term) == []


def _agency(footer):
    collector = ProfileCollector.__new__(ProfileCollector)
    return collector.detect_agency(f"<footer>{footer}</footer>", "client.example")


@pytest.mark.parametrize("credit", [
    "Site réalisé par", "Site r&eacute;alis&eacute; par", "Création du site internet :", "Conçu par",
])
def test_french_agency_credit(credit):
    found = _agency(f'{credit} <a href="https://studio.example">Studio Exemple</a>')
    assert found and found[0] == "Studio Exemple"


def test_a_french_partner_link_is_not_an_agency():
    assert _agency('Nos partenaires <a href="https://partner.example">Exemple</a>') is None


def test_french_page_is_read_from_the_html_lang():
    assert is_french_page('<!doctype html><html class="a" lang="fr-FR">')
    assert not is_french_page('<html lang="en">')
    assert not is_french_page('<html lang="fry">')


def test_language_rule():
    assert language_rule(SimpleNamespace(writer=WriterConfig())) == ""
    assert language_rule(SimpleNamespace()) == ""
    french = language_rule(SimpleNamespace(writer=WriterConfig(language="French")))
    assert "native French" in french and "vous" in french
    assert "vous" not in language_rule(SimpleNamespace(writer=WriterConfig(language="German")))


@pytest.mark.parametrize("host", ["doctolib.fr", "www.planity.com", "pagesjaunes.fr"])
def test_a_shared_platform_is_never_a_business_website(host):
    assert is_junk(host) and SHARED_PAGE.search(host)


@pytest.mark.parametrize("host", ["cabinet-exemple-avocat.example", "exemple.avocat.fr", "exemple.notaires.fr", "masociete.fr"])
def test_a_similar_name_is_kept(host):
    assert not is_junk(host) and not SHARED_PAGE.search(host)


def test_a_mirror_that_refuses_the_client_is_not_the_last_word():
    assert 406 in OpenStreetMap.RETRY_STATUSES
    assert 400 not in OpenStreetMap.RETRY_STATUSES


def _map(tmp_path, monkeypatch):
    db = sqlite3.connect(tmp_path / "osm_businesses.db")
    db.execute("CREATE TABLE meta (bounds TEXT)")
    db.execute("INSERT INTO meta VALUES ('[40.0, 0.0, 50.0, 9.0]')")
    db.execute("CREATE TABLE business (id INTEGER, kind TEXT, osm_id INTEGER, lat REAL, lon REAL, tags TEXT)")
    db.execute("CREATE TABLE tag (k TEXT, v TEXT, lat REAL, lon REAL, business INTEGER)")
    for n, lat, lon, tags in (
            (1, 48.60, 7.50, dict(craft="carpenter", name="Sans Site")),
            (2, 48.65, 7.50, dict(craft="carpenter", name="Avec Site", website="https://avec.example")),
            (3, 48.60, 7.51, dict(craft="carpenter", name="Page", website="https://www.facebook.com/x")),
            (4, 49.50, 7.50, dict(craft="carpenter", name="Trop Loin")),
            (5, 48.60, 7.50, dict(shop="bakery", name="Autre"))):
        db.execute("INSERT INTO business VALUES (?,?,?,?,?,?)", (n, "node", n, lat, lon, json.dumps(tags)))
        for k in ("craft", "shop"):
            if k in tags:
                db.execute("INSERT INTO tag VALUES (?,?,?,?,?)", (k, tags[k], lat, lon, n))
    db.commit()
    db.close()
    monkeypatch.setattr("sellbird.workspace_home.current_home",
                        lambda: SimpleNamespace(db_path=tmp_path / "sellbird.db"))


@pytest.mark.asyncio
async def test_a_downloaded_map_answers_without_the_network(tmp_path, monkeypatch):
    _map(tmp_path, monkeypatch)
    query = DiscoveryQuery(term="menuisier", location="Exemple", coordinate="48.6,7.5,19", limit=10)
    found = await OpenStreetMap().fetch(None, {}, query)       # no client: a request would fail
    assert {b.name for b in found} == {"Sans Site", "Avec Site", "Page"}
    assert found[0].name == "Avec Site" and found[0].domain == "avec.example"
    assert next(b for b in found if b.name == "Page").domain == ""


def test_a_circle_past_the_map_edge_is_not_answered(tmp_path, monkeypatch):
    _map(tmp_path, monkeypatch)
    assert OpenStreetMap._local_elements(["craft=carpenter"], 48.6, 8.95, 19) is None
    assert OpenStreetMap._local_elements(["craft=carpenter"], 30.0, 2.0, 19) is None
    # inside the box, but in a neighbouring country the map leaves out
    assert OpenStreetMap._local_elements(["craft=carpenter"], 45.0, 3.0, 19) is None
    # on the map, and truly none of that trade
    assert OpenStreetMap._local_elements(["craft=roofer"], 48.6, 7.5, 19) == []


def _page(head="", body=""):
    return f"<html><head>{head}</head><body>{body}{'<p>texte</p>' * 60}</body></html>"


VIEWPORT = '<meta name="viewport" content="width=device-width">'


def test_a_sound_site_has_no_faults():
    assert site_faults(_page(VIEWPORT, "&copy; 2012-2026 Exemple"), "https://a.example", 2026) == []
    assert site_faults("<html></html>", "http://a.example", 2026) == []


def test_each_fault_is_found():
    page = _page('<meta name="generator" content="WordPress 4.9.8">', "\u00a9 Exemple 2015")
    faults = "\n".join(site_faults(page, "http://a.example", 2026))
    for part in ("viewport", "http", "2015", "WordPress 4"):
        assert part in faults


@pytest.mark.parametrize("term, tag", [
    ("centre de congrès", "amenity=conference_centre"), ("domaine viticole", "craft=winery"),
    ("entreprise", "office=company"), ("entreprise de plomberie", "craft=plumber"),
])
def test_new_targets(term, tag):
    assert tag in OpenStreetMap()._tags(term)


@pytest.mark.asyncio
async def test_faults_reach_the_writer(tmp_path):
    from sellbird.models.company import Company
    from sellbird.signals import seed_signal_catalog
    from sellbird.site_facts import site_facts
    from sellbird.state import StateManager
    state = StateManager(str(tmp_path / "s.db"))
    await state.init_db()
    await seed_signal_catalog(state)
    cid = await state.add_company(Company(name="Exemple", domain="a.example"))
    await state.add_observation(company_id=cid, signal_code="WEAK_SITE", collector="profile",
                                value_num=1, value_text="the copyright line still says 2015")
    assert "The copyright line still says 2015" in "\n".join(await site_facts(state, cid))


@pytest.mark.asyncio
async def test_weakest_sites_get_a_contact_search_first(tmp_path):
    import aiosqlite

    from sellbird.signals import seed_signal_catalog
    from sellbird.state import StateManager

    state = StateManager(str(tmp_path / "s.db"))
    await state.init_db()
    await seed_signal_catalog(state)
    async with aiosqlite.connect(str(tmp_path / "s.db")) as db:
        for cid, faults in (("a", 0), ("b", 2), ("c", 1), ("d", None)):
            await db.execute("INSERT INTO companies (id, name, domain) VALUES (?, ?, ?)",
                             (cid, cid, f"{cid}.example"))
            if faults is not None:
                await db.execute(
                    "INSERT INTO observations (id, company_id, signal_code, value_num) "
                    "VALUES (?, ?, 'WEAK_SITE', ?)", (cid, cid, faults))
        await db.commit()
    found = [c["id"] for c in await state.companies_needing_prospects(limit=10)]
    assert found[:2] == ["b", "c"]
    assert sorted(found) == ["a", "b", "c", "d"]
