"""The French dashboard is the English one with its words changed, nothing else."""

import json
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import sellbird.config
import sellbird.dashboard as dash

WEB = dash.WEB_DIR


def _tags(html):
    html = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    return re.findall(r"<(/?\w+)[^>]*?(?:\bid=\"([^\"]*)\")?", html), re.findall(r'\bid="([^"]+)"', html)


def test_same_page_same_parts():
    en, fr = ((WEB / f).read_text(encoding="utf-8") for f in ("index.html", "index.fr.html"))
    assert _tags(en) == _tags(fr)
    assert re.findall(r'on\w+="[^"]*"', en) == re.findall(r'on\w+="[^"]*"', fr)
    assert '<html lang="fr"' in fr and "/static/app.fr.js" in fr


def test_same_functions_and_server_calls():
    en, fr = ((WEB / f).read_text(encoding="utf-8") for f in ("app.js", "app.fr.js"))
    fr = fr[:fr.index("// Messages the server writes in English")]
    for what in (r"^(?:async )?function (\w+)", r"'(/api/[^']*)'", r"getElementById\('([^']+)'\)"):
        assert re.findall(what, en, re.M) == re.findall(what, fr, re.M), what


@pytest.mark.parametrize("language,script", [("fr", "/static/app.fr.js"), ("en", "/static/app.js")])
def test_language_setting_picks_the_page(monkeypatch, language, script):
    monkeypatch.setattr(sellbird.config, "load_config",
                        lambda *a, **k: SimpleNamespace(dashboard=SimpleNamespace(language=language)))
    assert script in TestClient(dash.app, base_url="http://127.0.0.1").get("/").text


def test_no_config_still_opens(monkeypatch):
    def broken(*a, **k):
        raise ValueError
    monkeypatch.setattr(sellbird.config, "load_config", broken)
    assert "/static/app.js" in TestClient(dash.app, base_url="http://127.0.0.1").get("/").text


def test_translation_leaves_code_alone():
    """A curly quote inside an onclick would break the button it is on."""
    code = (WEB / "app.fr.js").read_text(encoding="utf-8").split("const _fr = ")[0]
    assert not re.search(r"\w\(’|=\s*’|’\)[;\"]", code)


def test_status_words_from_the_server_are_not_translated():
    """The page compares these ('sent', 'paused'); translating them breaks it."""
    code = (WEB / "app.fr.js").read_text(encoding="utf-8")
    line = next(l for l in code.splitlines() if l.startswith("const _fr = "))
    words = json.loads(line[len("const _fr = "):].rstrip(";"))["exact"]
    assert not [w for w in words if re.fullmatch(r"[a-z_]+", w)]
