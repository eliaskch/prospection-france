"""Le suivi commercial d'EK Development : fiches, actions du jour, historique, opportunités.

S'ajoute aux tables de Sellbird (``companies``, ``prospects``, ``suppressions``,
``phone_blocks``, ``meetings``) sans les modifier. Règles tenues ici :
- aucun email ne part sans qu'Elias l'ait validé (``approve``) : il entre alors dans la file d'envoi de Sellbird ;
- « envoyé » veut dire que Sellbird l'a envoyé (``sync_outbox``), ou qu'Elias l'a envoyé à la main et le confirme ;
- une opposition est définitive et bloque l'adresse et le numéro ;
- une seule action ouverte par type et par personne (index unique).
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
import unicodedata
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone

import aiosqlite
import pytz

from dbvision import library as lib
from sellbird.consent import normalise_phone
from sellbird.models.company import Company
from sellbird.models.prospect import Prospect
from sellbird.state import MAYBE_SENT_PREFIX, StateManager

PARIS = pytz.timezone("Europe/Paris")
CONFIG_KEY = "dbvision.config"
TEXTS_KEY = "dbvision.texts"
STATUSES = {"nouveau": "Nouveau", "a_contacter": "À contacter", "contacte": "Contacté",
            "discussion": "En discussion", "a_relancer": "À relancer", "client": "Client",
            "partenaire": "Partenaire", "non_interesse": "Non intéressé", "opposition": "Opposition"}
# Statuts de Sellbird après lesquels toute prospection s'arrête.
NATIVE_STOP = {"replied": "discussion", "interested": "discussion", "accepted_offer": "discussion",
               "meeting": "discussion", "not_interested": "non_interesse", "lost": "non_interesse",
               "closed": "client", "opted_out": "opposition"}
NATIVE_FOR = {"contacte": "contacted", "discussion": "replied", "non_interesse": "not_interested",
              "client": "closed"}
OUTREACH = ("email", "call", "reactivation")
MAX_CALL_TRIES = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS dbv_prospects (prospect_id TEXT PRIMARY KEY, category TEXT DEFAULT '',
  status TEXT DEFAULT 'nouveau', event TEXT DEFAULT '', context TEXT DEFAULT '', context_source TEXT DEFAULT '',
  siren TEXT DEFAULT '', country TEXT DEFAULT '', checked_on TEXT DEFAULT '', stop_reason TEXT DEFAULT '',
  updated_at TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS dbv_tasks (id TEXT PRIMARY KEY, prospect_id TEXT DEFAULT '', opp_id TEXT DEFAULT '',
  kind TEXT NOT NULL, template TEXT DEFAULT '', due_on TEXT NOT NULL, status TEXT DEFAULT 'open',
  step INTEGER DEFAULT -1, seq_start TEXT DEFAULT '', title TEXT DEFAULT '', subject TEXT DEFAULT '',
  body TEXT DEFAULT '', created_at TEXT DEFAULT '', done_at TEXT DEFAULT '');
CREATE UNIQUE INDEX IF NOT EXISTS uq_dbv_tasks_open ON dbv_tasks(prospect_id, opp_id, kind, template, title)
  WHERE status = 'open';
CREATE INDEX IF NOT EXISTS idx_dbv_tasks_due ON dbv_tasks(status, due_on);
CREATE TABLE IF NOT EXISTS dbv_log (id TEXT PRIMARY KEY, prospect_id TEXT DEFAULT '', task_id TEXT DEFAULT '',
  kind TEXT NOT NULL, result TEXT DEFAULT '', category TEXT DEFAULT '', first INTEGER DEFAULT 0,
  note TEXT DEFAULT '', subject TEXT DEFAULT '', body TEXT DEFAULT '', prev TEXT DEFAULT '',
  day TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_dbv_log_person ON dbv_log(prospect_id, at);
CREATE INDEX IF NOT EXISTS idx_dbv_log_day ON dbv_log(day);
CREATE TABLE IF NOT EXISTS dbv_opps (id TEXT PRIMARY KEY, prospect_id TEXT DEFAULT '', company TEXT DEFAULT '',
  contact TEXT DEFAULT '', event TEXT DEFAULT '', service TEXT DEFAULT '', stage TEXT DEFAULT 'besoin',
  estimated REAL DEFAULT 0, signed REAL DEFAULT 0, invoiced REAL DEFAULT 0, collected REAL DEFAULT 0,
  probability INTEGER DEFAULT 20, expected_on TEXT DEFAULT '', next_action TEXT DEFAULT '', next_on TEXT DEFAULT '',
  partner TEXT DEFAULT '', commission_pct REAL DEFAULT 0, planned_json TEXT DEFAULT '{}', real_json TEXT DEFAULT '{}',
  hours_planned REAL DEFAULT 0, hours_real REAL DEFAULT 0, notes TEXT DEFAULT '', signed_on TEXT DEFAULT '',
  created_at TEXT DEFAULT '', updated_at TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS dbv_events (id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
  starts_on TEXT DEFAULT '', ends_on TEXT DEFAULT '', city TEXT DEFAULT '', country TEXT DEFAULT '', venue TEXT DEFAULT '',
  site TEXT DEFAULT '', source_url TEXT DEFAULT '', checked_on TEXT DEFAULT '', notes TEXT DEFAULT '',
  created_at TEXT DEFAULT '', updated_at TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS dbv_event_links (event_id TEXT NOT NULL, company_id TEXT NOT NULL, role TEXT NOT NULL,
  source_url TEXT DEFAULT '', PRIMARY KEY (event_id, company_id, role));
CREATE TABLE IF NOT EXISTS dbv_partners (id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
  model TEXT DEFAULT 'apporteur', commission_pct REAL DEFAULT 10, contact TEXT DEFAULT '', email TEXT DEFAULT '',
  phone TEXT DEFAULT '', contract_on TEXT DEFAULT '', contract_note TEXT DEFAULT '', next_on TEXT DEFAULT '',
  notes TEXT DEFAULT '', created_at TEXT DEFAULT '', updated_at TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS dbv_payouts (id TEXT PRIMARY KEY, partner_id TEXT NOT NULL, amount REAL NOT NULL,
  paid_on TEXT NOT NULL, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS dbv_runs (id TEXT PRIMARY KEY, day TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT DEFAULT '',
  status TEXT DEFAULT 'running', searches INTEGER DEFAULT 0, prospects INTEGER DEFAULT 0, events INTEGER DEFAULT 0,
  rejected INTEGER DEFAULT 0, cost REAL DEFAULT 0, detail TEXT DEFAULT '', error TEXT DEFAULT '');
"""


class Refused(ValueError):
    """Une action impossible ; le message est montré à Elias tel quel."""


def now() -> datetime:
    return datetime.now(PARIS).replace(tzinfo=None, microsecond=0)


def today() -> date:
    return now().date()


def holidays(year: int) -> set[date]:
    """Les jours fériés français."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    n = h + k - 7 * m + 114
    easter = date(year, n // 31, n % 31 + 1)
    return {date(year, *d) for d in ((1, 1), (5, 1), (5, 8), (7, 14), (8, 15), (11, 1), (11, 11), (12, 25))} | {easter + timedelta(days=x) for x in (1, 39, 50)}


def workday(day: date) -> date:
    while day.weekday() > 4:
        day += timedelta(days=1)
    return day


def in_workdays(n: int, start: date | None = None) -> date:
    day = start or today()
    for _ in range(n):
        day = workday(day + timedelta(days=1))
    return day


def parse_day(value, *, future: bool = False) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        day = date.fromisoformat(raw[:10])
    except ValueError:
        raise Refused("La date n'est pas valide.") from None
    if future and day < today():
        raise Refused("Choisis une date à partir d'aujourd'hui.")
    return day.isoformat()


def number(value, *, low: float = 0, high: float = 100_000_000) -> float:
    try:
        n = float(str(value if value not in (None, "") else 0).replace("\u202f", "").replace("\xa0", "")
                  .replace(" ", "").replace("€", "").replace(",", "."))
    except ValueError:
        raise Refused("Un montant n'est pas un nombre.") from None
    if not low <= n <= high:   # refuse aussi NaN
        raise Refused("Un montant est hors limites.")
    return round(n, 2)


def phone_key(value) -> str:
    return normalise_phone(re.sub(r"\(0\)", "", str(value or "")), "33")


def name_key(value, *, event: bool = False) -> str:
    """La même entreprise ou le même événement, écrit autrement : sans accents, casse, année ni numéro d'édition."""
    text = unicodedata.normalize("NFKD", str(value or "").lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    if event:
        text = re.sub(r"\b(19|20)\d\d\b|\b\d+ ?(e|eme|er|ere|th|nd|rd|st)\b( edition)?|\bedition\b", " ", text)
    return " ".join(re.findall(r"[a-z0-9]+", text))


def web_url(value) -> str:
    raw = str(value or "").strip()
    if raw and not re.match(r"(?i)^https?://", raw):
        if ":" in raw.split("/")[0]:
            raise Refused("L'adresse web n'est pas valide.")
        raw = "https://" + raw
    return raw[:500]


def suggest_category(p: dict) -> str:
    text = " ".join(str(p.get(k) or "") for k in ("company", "industry", "co_industry", "co_description")).lower()
    return next((key for key, words in lib.CATEGORY_HINTS if any(w in text for w in words)), "")


def score(p: dict) -> dict:
    """La note sur 100 de la fiche. Chaque ligne dit d'où vient le chiffre."""
    cat = lib.CATEGORIES.get(p.get("category") or "")
    parts = []

    def add(label, got, top, why):
        parts.append({"label": label, "points": got, "max": top, "why": why})

    fit = 0 if not cat else 25 if cat[1] == 1 else 17
    add("Correspondance avec tes prestations", fit, 25, cat[0] if cat else "catégorie à choisir")
    context, source, event = p.get("context"), p.get("context_source"), p.get("event")
    signal = 25 if context and source and event else 20 if context and source else 12 if context or event else 0
    add("Besoin ou signal d'achat", signal, 25,
        "signal avec source" if context and source else "signal sans source" if signal else "aucun signal connu")
    add("Commandes répétées", cat[2] if cat else 0, 20, "estimation selon la catégorie")
    add("Potentiel économique", cat[3] if cat else 0, 15, "estimation selon la catégorie")
    seen = p.get("source") == "dbvision_auto"   # lu par le logiciel sur le site officiel
    email = {"verified": 5, "risky": 3}.get(p.get("email_status") or "", 4 if seen else 0) if p.get("email") else 0
    fresh = bool(p.get("checked_on")) and p["checked_on"] >= (today() - timedelta(days=180)).isoformat()
    add("Coordonnées vérifiées", email + (3 if p.get("phone") else 0) + (2 if fresh else 0), 10,
        ", ".join(x for x in ("email vérifié" if email == 5 else "email publié sur le site officiel" if email == 4 else "email non confirmé" if p.get("email") else "pas d'email",
                              "téléphone" if p.get("phone") else "", "contrôle récent" if fresh else "") if x))
    place = (p.get("country") or "").strip().lower()
    geo = 0 if not place else 5 if place in ("france", "fr") else 4 if place in ("belgique", "suisse", "luxembourg") else 2
    add("Zone géographique", geo, 5, p.get("country") or "pays non renseigné")
    total = sum(x["points"] for x in parts)
    label = ("Priorité élevée" if total >= 80 else "Intéressant" if total >= 60
             else "À approfondir" if total >= 40 else "Non prioritaire")
    return {"total": total, "label": label, "parts": parts}


def money(opp: dict, cfg: dict) -> dict:
    """Marges prévues et réelles. Directe = prix - coûts - commission ;
    économique = directe - valeur du temps d'Elias."""
    def margin(price, costs, hours):
        spent = sum(float(v or 0) for v in costs.values())
        commission = price * opp["commission_pct"] / 100
        direct = price - spent - commission
        economic = direct - hours * cfg["hourly_rate"]
        rate = lambda x: round(x / price * 100, 1) if price else None   # noqa: E731
        pct = rate(economic)
        level = "" if pct is None else "alerte" if pct < cfg["margin_alert"] else "bas" if pct < cfg["margin_target"] else "ok"
        return {"price": round(price, 2), "costs": round(spent, 2), "commission": round(commission, 2),
                "time": round(hours * cfg["hourly_rate"], 2), "direct": round(direct, 2), "direct_pct": rate(direct),
                "economic": round(economic, 2), "economic_pct": pct, "level": level}
    real = any(opp["real"].values()) or opp["hours_real"]
    return {"planned": margin(opp["signed"] or opp["estimated"], opp["planned"], opp["hours_planned"]),
            "real": margin(opp["signed"], opp["real"], opp["hours_real"]) if real and opp["signed"] else None,
            "commission_due": round(opp["collected"] * opp["commission_pct"] / 100, 2)}


PERSON_SQL = """SELECT p.id, p.first_name, p.last_name, p.title, p.email, p.email_status, p.email_verified,
  p.phone, p.linkedin_url, p.company_id, p.company, p.industry, p.source, p.source_url, p.status AS native_status,
  p.created_at, c.name AS co_name, c.website, c.domain, c.location, c.phone AS co_phone, c.industry AS co_industry,
  c.description AS co_description, c.source_url AS co_source_url,
  d.category, d.status, d.event, d.context, d.context_source, d.siren, d.country, d.checked_on, d.stop_reason, d.hook
  FROM prospects p LEFT JOIN companies c ON c.id = p.company_id LEFT JOIN dbv_prospects d ON d.prospect_id = p.id"""


APPROVING = asyncio.Lock()
HOLDS = {"pending_review": "Sellbird l'a retenu", "failed": "l'envoi a échoué", "cancelled": "l'envoi a été annulé", "rejected": "retiré de la file d'envoi"}
MANUAL_CAP = 200


def mail_config():
    """Les réglages de Sellbird, ou None s'ils ne sont pas lisibles."""
    try:
        from sellbird.config import load_config
        return load_config()
    except Exception:
        return None


def daily_cap() -> int:
    """Ce que la boîte peut envoyer aujourd'hui. Avant le premier jour d'envoi : le volume de ce premier jour, pour préparer d'avance."""
    cfg = mail_config()
    if cfg is None:
        return MANUAL_CAP
    ceiling, ramp = int(cfg.channels.email.max_daily_sends), cfg.channels.email.warmup
    return (ramp.daily_cap(ceiling, today()) or min(ceiling, ramp.start_sends)) if ramp else ceiling


def sent_day(value: str) -> str:
    """Le jour à Paris d'un envoi noté en UTC par Sellbird."""
    try:
        return datetime.fromisoformat(value).replace(tzinfo=timezone.utc).astimezone(PARIS).date().isoformat()
    except (TypeError, ValueError):
        return today().isoformat()


async def verify_address(email: str) -> str:
    from sellbird.integrations.email_finder import verify_published_address
    try:
        return await asyncio.wait_for(verify_published_address(email), 45)
    except Exception:
        return "guess"


def refused_text(subject: str, body: str, p: dict) -> str:
    """Pourquoi Sellbird refuserait ce texte à l'envoi, en français, ou ''."""
    from sellbird.email_style import style_problems
    from sellbird.gate import pre_send_check
    names = [n for n in (p["company"], p["first_name"], p["last_name"], p["event"]) if n]
    found = style_problems(subject, body, shape=False, names=names)
    if any("dash" in x for x in found):
        return "Le message contient un tiret entre deux mots. Remplace-le par un point ou une virgule."
    if any("exclamation" in x for x in found):
        return "Le message contient un point d'exclamation. Retire-le : les filtres anti-spam n'aiment pas ça."
    if any("formatting" in x for x in found):
        return "Le message contient une liste ou de la mise en forme. Écris des phrases simples."
    if found:
        return "Une formule du message fait trop publicitaire. Reformule-la."
    gate = pre_send_check("relecture@example.com", subject, body)
    return "" if gate else "Le message ne peut pas partir tel quel : " + "; ".join(gate.reasons)


class Store:
    def __init__(self, db_path: str):
        self.state = StateManager(db_path=db_path)

    async def ready(self) -> "Store":
        await self.state.init_db()
        async with self.db() as db:
            await db.executescript(SCHEMA)
            for table, column in (("dbv_prospects", "hook"), ("dbv_tasks", "hold"),
                                  ("dbv_tasks", "outbox_id"), ("dbv_log", "outbox_id")):
                if column not in {r[1] for r in await (await db.execute(f"PRAGMA table_info({table})")).fetchall()}:
                    await db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT DEFAULT ''")
            await db.commit()
        return self

    @asynccontextmanager
    async def db(self):
        async with self.state._connect() as db:
            db.row_factory = aiosqlite.Row
            yield db

    async def rows(self, sql: str, params=()) -> list[dict]:
        async with self.db() as db:
            async with db.execute(sql, params) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def run(self, sql: str, params=()) -> int:
        async with self.db() as db:
            cur = await db.execute(sql, params)
            await db.commit()
            return cur.rowcount

    # ── Réglages et textes ──

    async def _saved(self, key: str) -> dict:
        try:
            saved = json.loads(await self.state.get_setting(key) or "{}")
        except ValueError:
            saved = {}
        return saved if isinstance(saved, dict) else {}

    async def config(self) -> dict:
        return {**copy.deepcopy(lib.DEFAULTS), **await self._saved(CONFIG_KEY)}

    async def save_config(self, new: dict) -> dict:
        saved = await self._saved(CONFIG_KEY)
        for key, value in new.items():
            if key not in lib.DEFAULTS:
                continue
            default = lib.DEFAULTS[key]
            if key == "quotas":
                value = {g: [int(number(x, high=200)) for x in (list(value.get(g) or [0, 0]) + [0, 0])[:2]]
                         for g in lib.GROUPS}
            elif key == "sequence":
                days = [int(number(x, high=730)) for x in value]
                if len(days) != len(default) or days[0] != 0 or any(b <= a for a, b in zip(days, days[1:])):
                    raise Refused("Les délais de relance doivent être croissants.")
                value = [[d, *step[1:]] for d, step in zip(days, default)]
            elif key == "website":
                value = web_url(value)
            elif isinstance(default, (int, float)):
                value = number(value, high=100 if key.startswith(("margin", "commission")) else 20 if key.startswith("auto_") else 60 if key == "review_days" else 10_000_000)
            else:
                value = str(value or "").strip()[:2000 if key.startswith("review_") else 1000]
                if key.startswith("review_") and not value:
                    raise Refused("Le message de demande d'avis ne peut pas être vide.")
                if key == "signature" and not value:
                    raise Refused("La signature ne peut pas être vide.")
            saved[key] = value
        await self.state.set_setting(CONFIG_KEY, json.dumps(saved, ensure_ascii=False))
        return await self.config()

    async def texts(self) -> dict:
        saved = await self._saved(TEXTS_KEY)
        out = {"templates": copy.deepcopy(lib.TEMPLATES), "scripts": copy.deepcopy(lib.SCRIPTS),
               "objections": copy.deepcopy(lib.OBJECTIONS)}
        for kind in ("templates", "scripts"):
            for key, value in (saved.get(kind) or {}).items():
                if key in out[kind]:
                    out[kind][key].update(value)
        out["objections"] = saved.get("objections") or out["objections"]
        return out

    async def save_text(self, kind: str, key: str, value) -> None:
        saved = await self._saved(TEXTS_KEY)
        if kind == "objections":
            pairs = [[str(q).strip()[:300], str(a).strip()[:2000]] for q, a in value or [] if str(q).strip()]
            saved["objections"] = pairs
        elif kind in ("templates", "scripts") and key in getattr(lib, kind.upper()):
            if value is None:   # revenir au texte d'origine
                (saved.get(kind) or {}).pop(key, None)
            else:
                base = getattr(lib, kind.upper())[key]
                clean = {}
                for k, v in value.items():
                    if k not in base or k == "label":
                        continue
                    clean[k] = ([str(x).strip()[:300] for x in v if str(x).strip()][:12]
                                if isinstance(base[k], list) else str(v).strip()[:6000])
                    if not clean[k]:
                        raise Refused("Le texte ne peut pas être vide.")
                saved.setdefault(kind, {})[key] = clean
        else:
            raise Refused("Texte inconnu.")
        await self.state.set_setting(TEXTS_KEY, json.dumps(saved, ensure_ascii=False))

    # ── Personnes ──

    def _person(self, r: dict) -> dict:
        r["company"] = r.pop("co_name") or r["company"] or ""
        r["phone"] = r["phone"] or ""
        r["call_phone"] = r["phone"] or r.pop("co_phone", "") or ""
        r.pop("co_phone", None)
        r["name"] = f"{r['first_name'] or ''} {r['last_name'] or ''}".strip()
        if r["title"] == "General inbox":   # le mot de Sellbird pour contact@, info@…
            r["title"] = "Adresse générale"
        r["status"] = r["status"] or "nouveau"
        native = r["native_status"]
        if native == "opted_out":
            r["status"] = "opposition"
        elif r["status"] in ("nouveau", "a_contacter", "contacte", "a_relancer") and native in NATIVE_STOP:
            r["status"] = NATIVE_STOP[native]
        elif r["status"] == "nouveau" and native == "contacted":
            r["status"] = "contacte"
        for k in ("category", "event", "context", "context_source", "siren", "country", "checked_on", "stop_reason", "hook"):
            r[k] = r[k] or ""
        # Le métier choisi dans la recherche de Sellbird donne la catégorie ; elle se change dans la fiche.
        r["category"] = r["category"] or lib.INDUSTRIES.get((r["co_industry"] or r["industry"] or "").lower(), "")
        r["suggested"] = "" if r["category"] else suggest_category(r)
        r["source_url"] = r["source_url"] or r.pop("co_source_url") or ""
        r.pop("co_source_url", None)
        r["score"] = score(r)
        return r

    async def people(self) -> list[dict]:
        found = [self._person(r) for r in await self.rows(PERSON_SQL)]
        return sorted(found, key=lambda r: (-r["score"]["total"], r["company"].lower()))

    async def person(self, pid: str) -> dict:
        found = await self.rows(PERSON_SQL + " WHERE p.id = ?", (pid,))
        if not found:
            raise Refused("Cette fiche n'existe plus.")
        return self._person(found[0])

    async def blocked(self, p: dict) -> dict:
        """Ce qui est interdit : {'all': raison} ou {'email': …, 'phone': …}."""
        if p["status"] == "opposition":
            return {"all": "Opposition à la prospection"}
        out = {}
        if p["email"] and (why := await self.state.is_suppressed(p["email"])):
            if why == "opted_out":
                return {"all": "Cette adresse s'est opposée à la prospection"}
            out["email"] = "Adresse en erreur ou bloquée"
        if p["email_status"] == "invalid":
            out["email"] = "Adresse invalide"
        if p["call_phone"] and (key := phone_key(p["call_phone"])) and await self.state.phone_blocked(key):
            out["phone"] = "Ce numéro ne doit plus être appelé"
        return out

    async def lone_companies(self) -> list[dict]:
        """Les entreprises trouvées par Sellbird, sans interlocuteur connu."""
        found = await self.rows("SELECT id, name AS company, website, location, phone, industry, description AS co_description, "
                                "source_url FROM companies c WHERE NOT EXISTS (SELECT 1 FROM prospects p WHERE p.company_id = c.id) "
                                "ORDER BY created_at DESC LIMIT 500")
        return [{**c, "suggested": suggest_category(c)} for c in found]

    async def adopt(self, cid: str, category: str) -> dict:
        """Une entreprise sans interlocuteur devient une fiche à appeler (le nom reste vide)."""
        if category not in lib.CATEGORIES:
            raise Refused("Choisis une catégorie.")
        c = next((x for x in await self.lone_companies() if x["id"] == cid), None)
        if c is None:
            raise Refused("Cette entreprise a déjà une fiche.")
        if c["phone"] and await self.state.phone_blocked(phone_key(c["phone"])):
            raise Refused("Ce numéro est sur la liste d'opposition.")
        pid = await self.state.add_prospect(Prospect(company_id=cid, company=c["company"], phone=c["phone"] or "",
                                                     source="dbvision", source_url=c["source_url"] or ""))
        await self._set(pid, category=category)
        return await self.person(pid)

    async def _set(self, pid: str, **fields) -> None:
        fields["updated_at"] = now().isoformat()
        cols = list(fields)
        await self.run(
            f"INSERT INTO dbv_prospects (prospect_id, {', '.join(cols)}) VALUES ({', '.join('?' * (len(cols) + 1))}) "
            f"ON CONFLICT(prospect_id) DO UPDATE SET {', '.join(f'{c} = excluded.{c}' for c in cols)}",
            (pid, *fields.values()))

    async def save_person(self, pid: str, data: dict, source: str = "dbvision") -> dict:
        """Crée (pid vide) ou modifie une fiche. Rien n'est complété à la place d'Elias."""
        d = {k: str(v or "").strip()[:2000] for k, v in data.items() if not isinstance(v, (dict, list))}
        if d.get("category") and d["category"] not in lib.CATEGORIES:
            raise Refused("Catégorie inconnue.")
        email = d.get("email", "").lower()
        if email and not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>.]+", email):
            raise Refused("L'adresse email n'est pas valide.")
        if d.get("phone") and not phone_key(d["phone"]):
            raise Refused("Le numéro de téléphone n'est pas valide.")
        if d.get("siren"):
            d["siren"] = re.sub(r"\D", "", d["siren"])
            if len(d["siren"]) != 9:
                raise Refused("Un SIREN fait 9 chiffres.")
        for k in ("website", "linkedin_url", "source_url", "context_source"):
            if d.get(k) and not (k == "context_source" and " " in d[k]):
                d[k] = web_url(d[k])
        if "checked_on" in d:
            d["checked_on"] = parse_day(d["checked_on"])
        if not pid:
            if not d.get("company"):
                raise Refused("Indique au moins le nom de l'entreprise.")
            if email and await self.state.is_suppressed(email) == "opted_out":
                raise Refused("Cette personne s'est opposée à la prospection : elle ne peut pas être ajoutée.")
            if d.get("phone") and await self.state.phone_blocked(phone_key(d["phone"])):
                raise Refused("Ce numéro est sur la liste d'opposition : il ne peut pas être ajouté.")
            if email and await self.state.get_prospect_by_email(email):
                raise Refused("Cette adresse email existe déjà dans tes prospects.")
            domain = re.sub(r"(?i)^https?://(www\.)?", "", d.get("website", "")).split("/")[0].lower()
            known = None if domain else await self.rows(
                "SELECT id FROM companies WHERE lower(trim(name)) = lower(?) LIMIT 1", (d["company"],))
            cid = known[0]["id"] if known else await self.state.add_company(Company(
                name=d["company"], domain=domain, website=d.get("website", ""), location=d.get("location", ""),
                source=source, source_url=d.get("source_url", "")))
            same = [p for p in await self.people() if p["company_id"] == cid
                    and p["name"].lower() == f"{d.get('first_name', '')} {d.get('last_name', '')}".strip().lower()]
            if same:
                raise Refused("Cette personne existe déjà pour cette entreprise.")
            pid = await self.state.add_prospect(Prospect(
                company_id=cid, company=d["company"], first_name=d.get("first_name", ""),
                last_name=d.get("last_name", ""), email=email, title=d.get("title", ""), phone=d.get("phone", ""),
                linkedin_url=d.get("linkedin_url", ""), source=source, source_url=d.get("source_url", "")))
        else:
            before = await self.person(pid)
            if email and email != before["email"]:
                if await self.rows("SELECT 1 FROM prospects WHERE email = ? AND id != ?", (email, pid)):
                    raise Refused("Cette adresse email existe déjà dans tes prospects.")
            cols = {k: d[k] for k in ("first_name", "last_name", "title", "phone", "linkedin_url", "source_url") if k in d}
            if "email" in d and email != before["email"]:
                # Une nouvelle adresse n'est jamais présentée comme vérifiée.
                cols.update(email=email, email_status="", email_verified=0, source="dbvision")
            if cols:
                if cols.get("linkedin_url") and await self.rows(
                        "SELECT 1 FROM prospects WHERE linkedin_url = ? AND id != ?", (cols["linkedin_url"], pid)):
                    raise Refused("Ce profil LinkedIn existe déjà dans tes prospects.")
                await self.run(f"UPDATE prospects SET {', '.join(f'{c} = ?' for c in cols)}, updated_at = ? WHERE id = ?",
                               (*cols.values(), now().isoformat(), pid))
            if before["company_id"]:
                co = {c: d[k] for c, k in (("website", "website"), ("location", "location")) if k in d}
                if co:
                    await self.run(f"UPDATE companies SET {', '.join(f'{c} = ?' for c in co)} WHERE id = ?",
                                   (*co.values(), before["company_id"]))
        mine = {k: d[k] for k in ("category", "event", "context", "context_source", "siren", "country", "checked_on") if k in d}
        if "context" in mine:   # la phrase tirée de l'ancien contexte ne vaut plus
            old = await self.rows("SELECT context FROM dbv_prospects WHERE prospect_id = ?", (pid,))
            if old and old[0]["context"] != mine["context"]:
                mine["hook"] = ""
        await self._set(pid, **mine)
        if d.get("status"):
            await self.set_status(pid, d["status"])
        return await self.person(pid)

    async def set_status(self, pid: str, status: str) -> None:
        if status not in STATUSES:
            raise Refused("Statut inconnu.")
        p = await self.person(pid)
        if p["status"] == status:
            return
        if p["status"] == "opposition":
            raise Refused("Une opposition est définitive : le statut ne peut pas changer.")
        if status == "opposition":
            await self.oppose(pid, "")
            return
        await self._set(pid, status=status)
        if status in NATIVE_FOR:
            await self.state.update_prospect_status(pid, NATIVE_FOR[status])
        if status in ("discussion", "client", "partenaire", "non_interesse"):
            await self.stop(pid, STATUSES[status])
        await self.log(p, "status", result=status, note=STATUSES[status])

    async def log(self, p: dict, kind: str, **f) -> str:
        at = now()
        lid = uuid.uuid4().hex
        row = {"id": lid, "prospect_id": p.get("id", ""), "kind": kind, "category": p.get("category", ""),
               "day": at.date().isoformat(), "at": at.isoformat(), **f}
        await self.run(f"INSERT INTO dbv_log ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        return lid

    async def stop(self, pid: str, reason: str) -> int:
        await self.state.cancel_pending_outbox_for_prospect(pid, reason=reason)
        n = await self.run(
            f"UPDATE dbv_tasks SET status = 'cancelled', done_at = ? WHERE prospect_id = ? AND status = 'open' "
            f"AND kind IN ({', '.join('?' * len(OUTREACH))})", (now().isoformat(), pid, *OUTREACH))
        await self._set(pid, stop_reason=reason)
        return n

    async def oppose(self, pid: str, note: str) -> None:
        """Opposition : plus rien vers cette personne, cette adresse ni ce numéro."""
        p = await self.person(pid)
        if p["email"]:
            await self.state.add_suppression("address", p["email"], "opted_out", "dbvision")
        for number_ in {phone_key(p["phone"]), phone_key(p["call_phone"])} - {""}:
            await self.state.block_phone(number_, reason="opted_out", source="dbvision")
        await self.state.update_prospect_status(pid, "opted_out")
        await self.stop(pid, "Opposition à la prospection")
        await self._set(pid, status="opposition")
        await self.run("UPDATE dbv_tasks SET status = 'cancelled' WHERE prospect_id = ? AND status = 'open'", (pid,))
        await self.log(p, "opposition", note=note[:2000])

    # ── Actions ──

    async def add_task(self, pid: str, kind: str, due: date | str, *, template="", title="", step=-1,
                       seq_start="", opp_id="") -> None:
        if step >= 0:   # une étape de séquence remplace un rappel du même type
            await self.run("UPDATE dbv_tasks SET status = 'cancelled' WHERE prospect_id = ? AND kind = ? "
                           "AND status = 'open'", (pid, kind))
        await self.run(
            "INSERT OR IGNORE INTO dbv_tasks (id, prospect_id, opp_id, kind, template, due_on, step, seq_start, title, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, pid, opp_id, kind, template, str(due), step, seq_start, title, now().isoformat()))

    async def task(self, tid: str) -> dict:
        found = await self.rows("SELECT * FROM dbv_tasks WHERE id = ?", (tid,))
        if not found:
            raise Refused("Cette action n'existe plus.")
        return found[0]

    async def _close(self, task: dict, status: str = "done") -> None:
        """Ferme l'action une seule fois, même après un double clic."""
        if not await self.run("UPDATE dbv_tasks SET status = ?, done_at = ? WHERE id = ? AND status = 'open'",
                              (status, now().isoformat(), task["id"])):
            raise Refused("Cette action est déjà traitée.")

    async def _next_step(self, p: dict, task: dict, cfg: dict) -> None:
        if task["step"] < 0:
            return
        if task["seq_start"] and await self.rows("SELECT 1 FROM dbv_tasks WHERE prospect_id = ? AND seq_start = ? AND step > ?",
                                                 (p["id"], task["seq_start"], task["step"])):
            return   # la relance est partie avant l'appel : la suite est déjà prévue
        start = date.fromisoformat(task["seq_start"] or today().isoformat())
        for i in range(task["step"] + 1, len(cfg["sequence"])):
            days, kind, template = cfg["sequence"][i]
            if kind == "call" and not p["call_phone"] or kind == "email" and not p["email"]:
                continue
            due = workday(max(start + timedelta(days=days), today() + timedelta(days=1)))
            await self.add_task(p["id"], kind, due, template=template, step=i, seq_start=start.isoformat())
            return

    async def _overdue_follow_ups(self, by_id: dict, cfg: dict) -> None:
        """Une relance part à sa date même si l'appel prévu avant n'est pas fait. L'appel reste à faire."""
        for t in await self.rows("SELECT * FROM dbv_tasks WHERE status = 'open' AND kind = 'call' AND step >= 0 AND seq_start != ''"):
            p, i = by_id.get(t["prospect_id"]), t["step"] + 1
            if not p or not p["email"] or i >= len(cfg["sequence"]) or cfg["sequence"][i][1] != "email":
                continue
            due = workday(date.fromisoformat(t["seq_start"]) + timedelta(days=cfg["sequence"][i][0]))
            if due <= today() and not await self.rows("SELECT 1 FROM dbv_tasks WHERE prospect_id = ? AND seq_start = ? AND step > ?",
                                                      (p["id"], t["seq_start"], t["step"])):
                await self.add_task(p["id"], "email", due, template=cfg["sequence"][i][2], step=i, seq_start=t["seq_start"])

    def write(self, p: dict, template: str, cfg: dict, texts: dict) -> dict:
        """Le message prêt à copier. Un nom d'événement ou un contexte absent
        donne la version sans lui : rien n'est inventé."""
        first = template in ("", "initial")
        key = (p["category"] or lib.FALLBACK) if first else template
        tpl = texts["templates"].get(key) or texts["templates"][template]
        subject, body = tpl["subject"], tpl["body"]
        # « Bonjour Hélène » à contact@ d'une société savante : trop familier.
        mailbox, names = name_key(p["email"].split("@")[0]), [name_key(p[k]) for k in ("first_name", "last_name")]
        personal = p["category"] != "organisateur" or any(n and n.replace(" ", "") in mailbox.replace(" ", "") for n in names)
        values = {"prenom": p["first_name"] if personal else "", "nom": p["last_name"], "entreprise": p["company"],
                  "evenement": p["event"], "contexte": p["context"], "site": cfg["website"], "signature": cfg["signature"],
                  "proposition": lib.PROPOSITION[bool(p["website"])]}
        missing = [k for k in ("evenement", "contexte") if "{" + k + "}" in subject + body and not values[k]]
        if missing and tpl.get("alt_body"):
            subject, body = tpl["alt_subject"], tpl["alt_body"]
        hook = p["hook"] if first and not re.search(r"\{(evenement|contexte)\}", body) else ""
        # Une seule passe : une accolade dans une donnée du web n'est jamais réinterprétée.
        fill = lambda text: re.sub(r"\{(\w+)\}", lambda m: str(values.get(m[1]) or ""), text)   # noqa: E731
        subject, body = " ".join(fill(subject).split()), fill(body)
        body = re.sub(r"^(Bonjour|Hello) +,", r"\1,", body)
        if hook:   # une phrase tirée d'un fait relu sur leur site
            body = re.sub(r"\A(Bonjour[^\n]*,\n\n)", lambda m: m[1] + hook + "\n\n", body)
        # Les mentions (origine de l'adresse, opposition) sont ajoutées par Sellbird au moment de l'envoi.
        return {"subject": subject, "body": body.strip()}

    def script(self, p: dict, texts: dict) -> dict:
        s = copy.deepcopy(texts["scripts"].get(p["category"]) or texts["scripts"][lib.FALLBACK])

        def optional(m):
            block = m[1].replace("{evenement}", p["event"]).replace("{contexte}", p["context"])
            needs = [v for k, v in (("{evenement}", p["event"]), ("{contexte}", p["context"])) if k in m[1]]
            return block if all(needs) else ""
        s["script"] = re.sub(r"\[\[(.*?)\]\]", optional, s["script"], flags=re.S)
        return s

    async def card(self, task: dict, p: dict, cfg: dict, texts: dict) -> dict:
        blocked = await self.blocked(p)
        out = {**{k: task[k] for k in ("id", "kind", "template", "due_on", "title", "step")}, "person": p,
               "late": task["due_on"] < today().isoformat(), "blocked": blocked,
               "initial": task["kind"] == "email" and task["template"] in ("", "initial"),
               "history": await self.rows("SELECT kind, result, note, subject, day, at FROM dbv_log WHERE prospect_id = ? "
                                          "ORDER BY at DESC, rowid DESC LIMIT 6", (p["id"],))}
        if task["kind"] == "email":
            msg = self.write(p, task["template"], cfg, texts)
            out.update(subject=task["subject"] or msg["subject"], body=task["body"] or msg["body"],
                       edited=bool(task["body"]), hold=task["hold"], queued=bool(task["outbox_id"]))
        elif task["kind"] == "call":
            out["call"] = self.script(p, texts)
        return out

    # ── Aujourd'hui ──

    async def fill_day(self, people: list[dict], cfg: dict) -> dict:
        """Complète les nouvelles prises de contact du jour selon la répartition."""
        day = today().isoformat()
        done = await self.rows("SELECT kind, category, first, result FROM dbv_log WHERE day = ? AND kind IN ('email', 'call')", (day,))
        opened = await self.rows("SELECT prospect_id, kind, template, step, due_on FROM dbv_tasks WHERE status = 'open'")
        touched = {r["prospect_id"] for r in await self.rows(
            "SELECT DISTINCT prospect_id FROM dbv_tasks WHERE kind IN ('email', 'call', 'reactivation')")}
        touched |= {r["prospect_id"] for r in await self.rows("SELECT DISTINCT prospect_id FROM dbv_log WHERE kind IN ('email', 'call')")}
        # Déjà dans une campagne de Sellbird : pas de deuxième premier email.
        touched |= {r["prospect_id"] for r in await self.rows("SELECT DISTINCT prospect_id FROM outbox WHERE kind = 'sequence' "
                                                              "AND status IN ('pending_review', 'approved', 'sending', 'sent')")}
        by_id = {p["id"]: p for p in people}
        group = lambda cat: lib.CATEGORIES[cat][4] if cat in lib.CATEGORIES else ""   # noqa: E731
        busy = {by_id[i]["company_id"] for i in touched if i in by_id and by_id[i]["company_id"]}
        missing = {}
        calls = sum(1 for r in done if r["kind"] == "call") + sum(1 for t in opened if t["kind"] == "call" and t["due_on"] <= day and t["prospect_id"] in by_id)
        room = max(0, sum(q[1] for q in cfg["quotas"].values()) - calls)   # relances du jour comprises
        # Un congrès connu et daté d'abord, puis les fiches les mieux notées.
        people = sorted(people, key=lambda p: (not p["event"], -p["score"]["total"]))
        plan = [("email", g, False) for g in lib.GROUPS] + [("call", g, False) for g in lib.GROUPS]
        # L'objectif d'appels est tenu : à défaut d'organisateurs, une autre cible complète la liste.
        plan += [("call", g, True) for g in lib.GROUPS if any(cfg["quotas"].get(g, [0, 0]))]
        mails = await self.mail_room(cfg, by_id)
        for kind, g, extra in plan:
            quota = cfg["quotas"].get(g, [0, 0])[kind == "call"]
            have = sum(1 for r in done if r["kind"] == kind and group(r["category"]) == g and (r["first"] or kind == "call"))
            have += sum(1 for t in opened if t["kind"] == kind and t["due_on"] <= day and t["prospect_id"] in by_id
                        and group(by_id[t["prospect_id"]]["category"]) == g
                        and (kind == "call" or t["template"] == "initial"))
            need = room if extra else min(quota - have, room) if kind == "call" else min(quota - have, mails)
            for p in people if need > 0 else ():
                if need <= 0:
                    break
                if (group(p["category"]) != g or p["id"] in touched or p["company_id"] in busy and p["company_id"]
                        or p["status"] not in ("nouveau", "a_contacter")
                        or not (p["email"] if kind == "email" else p["call_phone"])):
                    continue
                if (blocked := await self.blocked(p)) and ("all" in blocked or ("phone" if kind == "call" else "email") in blocked):
                    continue
                if kind == "email":
                    await self.add_task(p["id"], "email", day, template="initial", step=0, seq_start=day)
                else:
                    await self.add_task(p["id"], "call", day)
                touched.add(p["id"])
                if p["company_id"]:
                    busy.add(p["company_id"])
                need -= 1
                room -= kind == "call"
                mails -= kind == "email"
            if need > 0 and not extra:
                missing.setdefault(kind, {})[g] = need
        if not room:
            missing.pop("call", None)
        return missing

    async def sync(self, people: list[dict]) -> None:
        """Arrête les relances de ceux qui ont répondu ou se sont opposés ailleurs dans Sellbird."""
        opened = {r["prospect_id"] for r in await self.rows(
            f"SELECT DISTINCT prospect_id FROM dbv_tasks WHERE status = 'open' AND kind IN ({', '.join('?' * len(OUTREACH))})", OUTREACH)}
        stored = {r["prospect_id"]: r["status"] for r in await self.rows("SELECT prospect_id, status FROM dbv_prospects")}
        for p in people:
            if p["native_status"] in NATIVE_STOP and p["status"] != "opposition" and p["status"] != stored.get(p["id"], "nouveau"):
                await self._set(p["id"], status=p["status"])
                await self.stop(p["id"], STATUSES[p["status"]])
                if p["native_status"] == "replied":   # vu par Sellbird dans la boîte
                    await self.log(p, "reply")
                    await self.add_task(p["id"], "todo", today(), title="Répondre à " + (p["name"] or p["company"]))
            if p["id"] not in opened:
                continue
            blocked = await self.blocked(p)
            if "all" in blocked:
                await self.stop(p["id"], blocked["all"])
            elif "email" in blocked:
                await self.run("UPDATE dbv_tasks SET status = 'cancelled' WHERE prospect_id = ? AND status = 'open' "
                               "AND kind = 'email'", (p["id"],))

    async def day(self) -> dict:
        cfg, texts = await self.config(), await self.texts()
        await self.sync_outbox()
        await self.sync(await self.people())
        people = await self.people()
        missing = await self.fill_day(people, cfg)
        by_id = {p["id"]: p for p in people}
        await self._overdue_follow_ups(by_id, cfg)
        day = today().isoformat()
        emails, calls, follow, todos, queued = await self.sellbird_drafts(by_id), [], [], [], []
        for t in await self.rows("SELECT * FROM dbv_tasks WHERE status = 'open' AND due_on <= ? ORDER BY due_on, created_at, rowid", (day,)):
            p = by_id.get(t["prospect_id"])
            if t["kind"] == "todo":
                todos.append({"id": t["id"], "title": t["title"], "due_on": t["due_on"], "person": p})
                continue
            if p is None:
                continue
            card = await self.card(t, p, cfg, texts)
            (queued if card.get("queued") else calls if t["kind"] == "call" else emails if card["initial"] else follow).append(card)
        waiting = [{"id": c["id"], "sellbird": False, "company": c["person"]["company"], "subject": c["subject"]} for c in queued]
        for o in await self.rows("SELECT o.id, o.prospect_id, o.subject FROM outbox o WHERE o.kind = 'sequence' AND o.status = 'approved' "
                                 "AND NOT EXISTS (SELECT 1 FROM dbv_tasks t WHERE t.outbox_id = o.id) ORDER BY o.created_at LIMIT 200"):
            if p := by_id.get(o["prospect_id"]):
                waiting.append({"id": o["id"], "sellbird": True, "company": p["company"], "subject": o["subject"]})
        counts = {r["k"]: r["n"] for r in await self.rows(
            "SELECT CASE WHEN kind = 'call' THEN 'calls' WHEN first THEN 'emails' ELSE 'follow' END AS k, COUNT(*) AS n "
            "FROM dbv_log WHERE day = ? AND kind IN ('email', 'call') GROUP BY k", (day,))}
        limit = (today() + timedelta(days=3)).isoformat()
        meetings = [{**m, "person": by_id.get(m["prospect_id"])} for m in await self.rows(
            "SELECT id, prospect_id, starts_at, note FROM meetings WHERE status = 'booked' AND starts_at >= ? AND starts_at < ? "
            "ORDER BY starts_at", (day, limit))]
        opps = [o for o in await self.opps() if o["stage"] not in ("signe", "perdu") and o["next_on"] and o["next_on"] <= day]
        partners = [x for x in await self.partners() if x["next_on"] and x["next_on"] <= day]
        runs = await self.rows("SELECT * FROM dbv_runs WHERE day >= ? ORDER BY started_at DESC LIMIT 1", ((today() - timedelta(days=1)).isoformat(),))
        return {"partners": partners, "run": runs[0] if runs else None, "friday": today().weekday() == 4,
                "splash": lib.SPLASHES[today().toordinal() % len(lib.SPLASHES)],
                "day": day, "sending": await self.sending(), "queued": waiting,
                "emails": emails, "calls": calls, "follow": follow, "todos": todos, "meetings": meetings,
                "opps": opps, "missing": missing, "done": {"emails": 0, "calls": 0, "follow": 0, **counts},
                "targets": {"emails": min(sum(q[0] for q in cfg["quotas"].values()), daily_cap()), "calls": sum(q[1] for q in cfg["quotas"].values())},
                "to_sort": sum(1 for p in people if not p["category"] and p["status"] != "opposition"),
                "objections": texts["objections"]}

    # ── Envoi : un seul expéditeur, la file de Sellbird (échauffement, horaires, signature, pause) ──

    async def mail_room(self, cfg: dict, by_id: dict) -> int:
        """Combien de nouveaux premiers emails préparer : jamais plus que ce que la boîte peut envoyer dans la journée."""
        day = today().isoformat()
        busy = (await self.rows(
            "SELECT (SELECT COUNT(*) FROM dbv_tasks WHERE status = 'open' AND kind = 'email' AND due_on <= ?) + "
            "(SELECT COUNT(*) FROM dbv_log WHERE kind = 'email' AND day = ?) + (SELECT COUNT(*) FROM outbox o WHERE o.kind = 'sequence' "
            "AND o.status IN ('pending_review', 'approved') AND o.step = 1 AND NOT EXISTS (SELECT 1 FROM dbv_tasks t WHERE t.outbox_id = o.id)) AS n",
            (day, day)))[0]["n"]
        return max(0, daily_cap() - busy)

    async def sending(self) -> dict:
        """Ce que la page montre de la boîte d'envoi."""
        cfg = mail_config()
        waiting = await self.rows("SELECT COUNT(*) AS n FROM outbox WHERE status = 'approved'")
        ramp = cfg.channels.email.warmup if cfg else None
        return {"address": cfg.persona.email if cfg else "", "paused": bool(await self.state.get_setting("sending_paused")),
                "cap": ramp.daily_cap(int(cfg.channels.email.max_daily_sends), today()) if ramp else daily_cap(),
                "waiting": waiting[0]["n"]}

    async def sellbird_drafts(self, by_id: dict) -> list[dict]:
        """Les brouillons des campagnes de Sellbird, à relire au même endroit que les autres."""
        out = []
        for o in await self.rows("SELECT o.* FROM outbox o WHERE o.kind = 'sequence' AND o.status = 'pending_review' AND NOT EXISTS "
                                 "(SELECT 1 FROM dbv_tasks t WHERE t.outbox_id = o.id) ORDER BY o.step, o.created_at LIMIT 100"):
            if not (p := by_id.get(o["prospect_id"])):
                continue
            out.append({"id": o["id"], "sellbird": True, "kind": "email", "template": "", "due_on": today().isoformat(), "title": "", "step": o["step"] - 1,
                        "person": p, "late": False, "blocked": await self.blocked(p), "initial": o["step"] <= 1, "subject": o["subject"], "body": o["body"],
                        "edited": False, "hold": o["error"] or "", "queued": False,
                        "history": await self.rows("SELECT kind, result, note, subject, day, at FROM dbv_log WHERE prospect_id = ? "
                                                   "ORDER BY at DESC, rowid DESC LIMIT 6", (p["id"],))})
        return out

    async def approve(self, tid: str) -> None:
        """Elias valide ce texte : il entre dans la file d'envoi de Sellbird, une seule fois."""
        async with APPROVING:
            t = await self.task(tid)
            if t["kind"] != "email" or t["status"] != "open":
                raise Refused("Cette action est déjà traitée.")
            if t["outbox_id"]:
                raise Refused("Cet email est déjà validé.")
            p, cfg = await self.person(t["prospect_id"]), mail_config()
            blocked = await self.blocked(p)
            if "all" in blocked or "email" in blocked:
                raise Refused(blocked.get("all") or blocked["email"])
            if not p["email"]:
                raise Refused("Ajoute d'abord une adresse email.")
            if await self.rows("SELECT 1 FROM outbox WHERE prospect_id = ? AND kind = 'sequence' AND status IN ('pending_review', 'approved', 'sending')", (p["id"],)):
                raise Refused("Un autre email attend déjà pour cette personne.")
            if await self.state.colleague_who_replied(p["id"]):
                raise Refused("Quelqu'un de cette entreprise a déjà répondu : écris-lui directement.")
            msg = {"subject": t["subject"], "body": t["body"]} if t["body"] else self.write(p, t["template"], await self.config(), await self.texts())
            if why := refused_text(msg["subject"], msg["body"], p):
                raise Refused(why)
            await self._check_address(p, bool(cfg and cfg.channels.email.send_to_risky))
            sent = (await self.rows("SELECT (SELECT COUNT(*) FROM outbox WHERE prospect_id = ? AND kind = 'sequence' AND status = 'sent') + "
                                    "(SELECT COUNT(*) FROM dbv_log WHERE prospect_id = ? AND kind = 'email' AND outbox_id = '') AS n", (p["id"], p["id"])))[0]["n"]
            if not sent and p["native_status"] in ("new", "contacted"):
                # Appelée sans réponse, elle est « contactée » : son premier email ne doit pas passer pour un doublon.
                await self.state.update_prospect_status(p["id"], "queued")
            oid = await self.state.add_outbox_item(prospect_id=p["id"], to_email=p["email"], subject=msg["subject"], body=msg["body"],
                                                   send_at=datetime.now(timezone.utc).replace(tzinfo=None).isoformat(), status="approved", step=sent + 1, approved_by="you")
            if not oid:
                raise Refused("Cet email n'a pas pu entrer dans la file d'envoi.")
            await self.run("UPDATE dbv_tasks SET outbox_id = ?, subject = ?, body = ?, hold = '' WHERE id = ?", (oid, msg["subject"], msg["body"], tid))

    async def _check_address(self, p: dict, risky_ok: bool) -> None:
        """Une adresse jamais contrôlée l'est maintenant : une erreur abîme la réputation de la boîte."""
        status = p["email_status"] or "guess"
        if status == "guess":
            status = await verify_address(p["email"])
            await self.run("UPDATE prospects SET email_status = ?, email_verified = ? WHERE id = ?", (status, int(status == "verified"), p["id"]))
        if status == "invalid":
            raise Refused("Cette adresse n'existe pas. Trouve-en une autre avant d'écrire.")
        if status != "verified" and not (status == "risky" and risky_ok):
            raise Refused("Cette adresse n'a pas pu être confirmée : l'email ne partira pas, pour protéger ta boîte. Tu peux appeler, ou écrire toi-même.")

    async def unapprove(self, tid: str) -> None:
        """Retire un email validé, s'il n'est pas déjà parti."""
        t = await self.task(tid)
        if not t["outbox_id"]:
            raise Refused("Cet email n'est pas dans la file d'envoi.")
        if not await self.state.reject_outbox_item(t["outbox_id"]):
            raise Refused("Cet email est déjà parti, ou en train de partir.")
        await self.run("UPDATE dbv_tasks SET outbox_id = '' WHERE id = ?", (tid,))

    async def sync_outbox(self) -> None:
        """Rapporte dans le suivi ce que Sellbird a réellement envoyé, retenu ou annulé."""
        cfg = await self.config()
        for t in await self.rows("SELECT t.*, o.status AS o_status, o.error AS o_error, o.sent_at AS o_sent, o.subject AS o_subject, o.body AS o_body "
                                 "FROM dbv_tasks t JOIN outbox o ON o.id = t.outbox_id WHERE t.status = 'open' AND o.status NOT IN ('approved', 'sending')"):
            if t["o_status"] == "sent":
                try:
                    p = await self.person(t["prospect_id"])
                    await self._emailed(t, p, cfg, {"subject": t["o_subject"], "body": t["o_body"]}, sent_day(t["o_sent"]), t["outbox_id"])
                except Refused:   # une autre page vient de le noter
                    pass
                continue
            if t["o_status"] == "pending_review":
                await self.state.reject_outbox_item(t["outbox_id"])
            if (t["o_error"] or "").startswith(MAYBE_SENT_PREFIX):
                why = "il est peut-être déjà parti. Regarde dans tes messages envoyés avant de le renvoyer"
            else:
                why = HOLDS.get(t["o_status"], "à vérifier") + (f" ({t['o_error'][:160]})" if t["o_error"] else "")
            await self.run("UPDATE dbv_tasks SET outbox_id = '', hold = ? WHERE id = ? AND status = 'open'", (why, t["id"]))
        # Les emails des campagnes de Sellbird comptent aussi : même historique, mêmes totaux.
        for o in await self.rows("SELECT * FROM outbox o WHERE o.kind = 'sequence' AND o.status = 'sent' AND NOT EXISTS "
                                 "(SELECT 1 FROM dbv_log l WHERE l.outbox_id = o.id) ORDER BY o.sent_at"):
            try:
                p = await self.person(o["prospect_id"])
            except Refused:
                continue
            day = sent_day(o["sent_at"])
            await self.log(p, "email", outbox_id=o["id"], result="initial" if o["step"] <= 1 else "relance", first=int(o["step"] <= 1),
                           subject=o["subject"], body=o["body"], day=day)

    async def edit_email(self, tid: str, subject: str, body: str) -> None:
        if (await self.task(tid))["outbox_id"]:
            raise Refused("Cet email est validé : retire-le de la file d'envoi pour le modifier.")
        if not subject.strip() or not body.strip():
            raise Refused("L'objet et le message ne peuvent pas être vides.")
        if not await self.run("UPDATE dbv_tasks SET subject = ?, body = ?, hold = '' WHERE id = ? AND status = 'open' AND kind = 'email'",
                              (" ".join(subject.split())[:300], body.strip()[:10000], tid)):
            raise Refused("Cette action est déjà traitée.")

    async def email_sent(self, tid: str, on: str = "") -> str:
        """Elias a envoyé ce message à la main, hors du logiciel, et le confirme."""
        t = await self.task(tid)
        if t["kind"] != "email":
            raise Refused("Ce n'est pas un email.")
        if t["outbox_id"]:
            raise Refused("Cet email est validé et va partir tout seul. Retire-le d'abord de la file d'envoi.")
        p, cfg = await self.person(t["prospect_id"]), await self.config()
        blocked = await self.blocked(p)
        if "all" in blocked or "email" in blocked:
            raise Refused(blocked.get("all") or blocked["email"])
        if not p["email"]:
            raise Refused("Ajoute d'abord une adresse email.")
        msg = {"subject": t["subject"], "body": t["body"]} if t["body"] else self.write(p, t["template"], cfg, await self.texts())
        return await self._emailed(t, p, cfg, msg, on)

    async def _emailed(self, t: dict, p: dict, cfg: dict, msg: dict, on: str = "", outbox_id: str = "") -> str:
        """Note l'envoi et prévoit la suite. Les règles ont été contrôlées avant."""
        await self._close(t)
        lid = await self.log(p, "email", outbox_id=outbox_id, result=t["template"], first=int(t["template"] == "initial"), task_id=t["id"], prev=json.dumps(
            {"status": p["status"], "native": p["native_status"]}), **msg, **({"day": on} if on else {}))
        if p["status"] in ("nouveau", "a_contacter", "a_relancer"):
            await self._set(p["id"], status="contacte", stop_reason="")
            await self.state.update_prospect_status(p["id"], "contacted")
        if t["step"] == 0:   # J0 est le jour réel de l'envoi, pas celui de la préparation
            t["seq_start"] = on or today().isoformat()
        await self._next_step(p, t, cfg)
        return lid

    async def undo_email(self, lid: str) -> None:
        found = await self.rows("SELECT * FROM dbv_log WHERE id = ? AND kind = 'email' AND day = ?", (lid, today().isoformat()))
        if not found:
            raise Refused("Cet envoi ne peut plus être annulé.")
        row = found[0]
        later = await self.rows("SELECT 1 FROM dbv_log WHERE prospect_id = ? AND rowid > (SELECT rowid FROM dbv_log WHERE id = ?)",
                                (row["prospect_id"], lid))
        if later:
            raise Refused("Il y a eu une action depuis : l'envoi ne peut plus être annulé.")
        if row["outbox_id"]:
            raise Refused("Cet email est vraiment parti : il ne peut pas être annulé.")
        t = await self.task(row["task_id"])
        prev = json.loads(row["prev"] or "{}")
        async with self.db() as db:
            if t["step"] >= 0:
                await db.execute("DELETE FROM dbv_tasks WHERE prospect_id = ? AND status = 'open' AND step > ?", (t["prospect_id"], t["step"]))
            await db.execute("UPDATE dbv_tasks SET status = 'open', done_at = '' WHERE id = ?", (t["id"],))
            await db.execute("DELETE FROM dbv_log WHERE id = ?", (lid,))
            await db.execute("UPDATE dbv_prospects SET status = ? WHERE prospect_id = ?", (prev.get("status", "nouveau"), t["prospect_id"]))
            await db.execute("UPDATE prospects SET status = ? WHERE id = ? AND status = 'contacted'", (prev.get("native") or "new", t["prospect_id"]))
            await db.commit()

    async def postpone(self, tid: str, until: str) -> None:
        day = parse_day(until, future=True)
        if not day:
            raise Refused("Choisis une date.")
        if not await self.run("UPDATE dbv_tasks SET due_on = ? WHERE id = ? AND status = 'open'", (day, tid)):
            raise Refused("Cette action est déjà traitée.")

    async def skip(self, tid: str) -> None:
        t = await self.task(tid)
        if t["outbox_id"]:
            await self.unapprove(tid)
        await self._close(t, "skipped")
        # Ignorer le premier email écarte la personne ; ignorer une relance passe à l'étape suivante.
        if t["prospect_id"] and t["step"] > 0:
            await self._next_step(await self.person(t["prospect_id"]), t, await self.config())

    async def finish_todo(self, tid: str) -> None:
        t = await self.task(tid)
        if t["kind"] not in ("todo", "reactivation"):
            raise Refused("Cette action se termine depuis son écran.")
        if t["kind"] == "reactivation":   # Elias juge la reprise pertinente
            p = await self.person(t["prospect_id"])
            if "all" in (blocked := await self.blocked(p)):
                raise Refused(blocked["all"])
            await self._close(t)
            kind = "email" if p["email"] and "email" not in blocked else "call"
            await self.add_task(p["id"], kind, today(), template="initial" if kind == "email" else "")
            return
        await self._close(t)

    async def replied(self, pid: str, note: str) -> None:
        p = await self.person(pid)
        await self.log(p, "reply", note=note[:2000])
        await self._set(pid, status="discussion")
        await self.state.update_prospect_status(pid, "replied")
        await self.stop(pid, "A répondu")
        await self.add_task(pid, "todo", today(), title="Répondre à " + (p["name"] or p["company"]))

    async def bounced(self, pid: str) -> None:
        p = await self.person(pid)
        if not p["email"]:
            raise Refused("Cette fiche n'a pas d'adresse email.")
        await self.state.add_suppression("address", p["email"], "bounced", "dbvision")
        await self.run("UPDATE prospects SET email_status = 'invalid', email_verified = 0 WHERE id = ?", (pid,))
        await self.log(p, "bounce", note=p["email"])
        await self.stop(pid, "Adresse en erreur")
        await self.add_task(pid, "todo", in_workdays(1), title="Trouver la bonne adresse de " + (p["name"] or p["company"]))

    async def call_done(self, tid: str, result: str, note: str = "", on: str = "", at: str = "", email: str = "") -> dict:
        if result not in lib.CALL_RESULTS:
            raise Refused("Résultat d'appel inconnu.")
        t = await self.task(tid)
        if t["kind"] != "call":
            raise Refused("Ce n'est pas un appel.")
        p, cfg = await self.person(t["prospect_id"]), await self.config()
        pid, who, out = p["id"], p["name"] or p["company"], {}
        # Tout est contrôlé avant d'écrire : un refus ne laisse rien à moitié fait.
        if on:
            on = parse_day(on, future=True)
        if result == "future_need" and not on:
            raise Refused("Choisis la date du rappel.")
        if result == "meeting":
            try:
                at = datetime.fromisoformat(at).replace(tzinfo=None).isoformat(timespec="minutes")
            except ValueError:
                raise Refused("Choisis la date et l'heure du rendez-vous.") from None
            if at < now().isoformat():
                raise Refused("Le rendez-vous est dans le passé.")
        if result == "email_requested":
            if email and email.strip().lower() != p["email"]:
                p = await self.save_person(pid, {"email": email})
            if not p["email"]:
                raise Refused("Note l'adresse email donnée au téléphone.")
        await self._close(t)
        await self.log(p, "call", result=result, note=note[:2000], task_id=tid,
                       first=int(not await self.rows("SELECT 1 FROM dbv_log WHERE prospect_id = ? AND kind IN ('call', 'email')", (pid,))))
        if result in ("no_answer", "voicemail"):
            if p["status"] in ("nouveau", "a_contacter"):
                await self._set(pid, status="contacte")
                await self.state.update_prospect_status(pid, "contacted")
            await self._next_step(p, t, cfg)
            recent = await self.rows("SELECT result FROM dbv_log WHERE prospect_id = ? AND kind = 'call' ORDER BY at DESC, rowid DESC LIMIT ?",
                                     (pid, MAX_CALL_TRIES))
            tired = len(recent) == MAX_CALL_TRIES and all(r["result"] in ("no_answer", "voicemail") for r in recent)
            planned = await self.rows("SELECT 1 FROM dbv_tasks WHERE prospect_id = ? AND status = 'open' AND kind = 'call'", (pid,))
            if on or not tired and not planned:
                await self.add_task(pid, "call", on or in_workdays(2 if result == "no_answer" else 3))
            elif tired and t["step"] < 0 and p["email"] and not await self.rows(
                    "SELECT 1 FROM dbv_log WHERE prospect_id = ? AND kind = 'email'", (pid,)):
                await self.add_task(pid, "email", in_workdays(1), template="initial", step=0, seq_start=today().isoformat())
            return out
        if result == "opposition":
            await self.oppose(pid, note)
            return out
        await self.stop(pid, lib.CALL_RESULTS[result][0])
        if result in ("wrong_person", "bad_contact"):
            title = ("Trouver le bon interlocuteur chez " + p["company"] if result == "wrong_person"
                     else "Corriger les coordonnées de " + who)
            await self.add_task(pid, "todo", on or in_workdays(1), title=title)
            await self._set(pid, status="a_contacter")
            return out
        if result == "not_interested":
            await self._set(pid, status="non_interesse")
            await self.state.update_prospect_status(pid, "not_interested")
            return out
        if result == "has_provider":
            await self._set(pid, status="a_relancer")
            await self.add_task(pid, "reactivation", on or workday(today() + timedelta(days=90)))
            return out
        if result == "future_need":
            await self._set(pid, status="a_relancer")
            await self.add_task(pid, "call", on)
            return out
        await self._set(pid, status="discussion")
        await self.state.update_prospect_status(pid, "replied")
        if result == "email_requested":
            await self.add_task(pid, "email", today(), template="apres_appel")
        elif result == "interested":
            await self.add_task(pid, "call", on or in_workdays(2))
        elif result == "meeting":
            await self.state.record_booking(pid, starts_at=at, note=note)
            ready = date.fromisoformat(at[:10]) - timedelta(days=1)
            while ready.weekday() > 4:
                ready -= timedelta(days=1)
            await self.add_task(pid, "todo", max(ready, today()), title="Préparer le rendez-vous avec " + who)
        elif result == "quote":
            out["opp"] = (await self.save_opp("", {"prospect_id": pid, "next_action": "Envoyer le devis",
                                                    "next_on": on or in_workdays(1).isoformat(), "notes": note}))["id"]
        return out

    async def plan_action(self, pid: str, kind: str, on: str = "", title: str = "") -> None:
        """Elias ajoute lui-même un email, un appel ou une tâche."""
        p = await self.person(pid)
        blocked = await self.blocked(p)
        if "all" in blocked or kind == "email" and "email" in blocked or kind == "call" and "phone" in blocked:
            raise Refused(blocked.get("all") or blocked.get("email") or blocked["phone"])
        day = parse_day(on, future=True) or today().isoformat()
        if kind == "email":
            if not p["email"]:
                raise Refused("Ajoute d'abord une adresse email.")
            if not p["category"]:
                raise Refused("Choisis d'abord la catégorie.")
            before = await self.rows("SELECT 1 FROM dbv_log WHERE prospect_id = ? AND kind = 'email'", (pid,))
            await self.add_task(pid, "email", day, template="relance_1" if before else "initial",
                                step=-1 if before else 0, seq_start="" if before else day)
        elif kind == "call":
            if not p["call_phone"]:
                raise Refused("Ajoute d'abord un numéro de téléphone.")
            await self.add_task(pid, "call", day)
        elif kind == "todo" and title.strip():
            await self.add_task(pid, "todo", day, title=title.strip()[:300])
        else:
            raise Refused("Écris ce qu'il y a à faire.")

    async def sheet(self, pid: str) -> dict:
        p = await self.person(pid)
        return {"person": p, "blocked": await self.blocked(p),
                "history": await self.rows("SELECT id, kind, result, note, subject, body, at FROM dbv_log WHERE prospect_id = ? ORDER BY at DESC, rowid DESC", (pid,)),
                "tasks": await self.rows("SELECT id, kind, template, due_on, title FROM dbv_tasks WHERE prospect_id = ? AND status = 'open' ORDER BY due_on", (pid,)),
                "meetings": await self.rows("SELECT starts_at, note FROM meetings WHERE prospect_id = ? ORDER BY starts_at DESC", (pid,)),
                "opps": [o for o in await self.opps() if o["prospect_id"] == pid],
                "colleagues": [{"id": r["id"], "name": f"{r['first_name']} {r['last_name']}".strip(), "title": r["title"]}
                               for r in await self.rows("SELECT id, first_name, last_name, title FROM prospects WHERE company_id = ? AND company_id != '' AND id != ?", (p["company_id"], pid))]}

    async def add_note(self, pid: str, note: str) -> None:
        if not note.strip():
            raise Refused("La note est vide.")
        await self.log(await self.person(pid), "note", note=note.strip()[:2000])

    # ── Opportunités ──

    async def opps(self) -> list[dict]:
        cfg = await self.config()
        out = []
        for o in await self.rows("SELECT * FROM dbv_opps ORDER BY created_at DESC"):
            o["planned"], o["real"] = json.loads(o.pop("planned_json") or "{}"), json.loads(o.pop("real_json") or "{}")
            o["money"] = money(o, cfg)
            out.append(o)
        return out

    async def save_opp(self, oid: str, data: dict) -> dict:
        cfg = await self.config()
        current = next((o for o in await self.opps() if o["id"] == oid), None)
        if oid and current is None:
            raise Refused("Cette opportunité n'existe plus.")
        row: dict = {}
        for k in ("company", "contact", "event", "service", "next_action", "partner", "notes"):
            if k in data:
                row[k] = str(data[k] or "").strip()[:4000]
        for k in ("estimated", "signed", "invoiced", "collected", "hours_planned", "hours_real"):
            if k in data:
                row[k] = number(data[k])
        for k in ("probability", "commission_pct"):
            if k in data:
                row[k] = number(data[k], high=100)
        for k in ("expected_on", "next_on"):
            if k in data:
                row[k] = parse_day(data[k])
        for k in ("planned", "real"):
            if isinstance(data.get(k), dict):
                row[k + "_json"] = json.dumps({c: number(data[k].get(c)) for c in lib.COSTS})
        old = current or {"stage": "", "partner": "", "commission_pct": 0, "signed": 0, "estimated": 0, "signed_on": ""}
        stage = str(data.get("stage") or old["stage"] or "besoin")
        if stage not in lib.STAGES:
            raise Refused("Étape inconnue.")
        row["stage"] = stage
        if row.get("partner") and not old["partner"] and not row.get("commission_pct") and not old["commission_pct"]:
            known = await self.rows("SELECT commission_pct, model FROM dbv_partners WHERE name_key = ?", (name_key(row["partner"]),))
            row["commission_pct"] = known[0]["commission_pct"] if known else cfg["commission_pct"]
        if stage != old["stage"]:
            row.setdefault("probability", {"besoin": 20, "rdv": 40, "devis": 50, "nego": 70, "signe": 100, "perdu": 0}[stage])
            if stage == "devis" and not data.get("next_on"):
                row["next_on"], row["next_action"] = in_workdays(int(cfg["quote_follow_days"])).isoformat(), "Relancer le devis"
            if stage == "signe":
                if not row.get("signed") and not old["signed"]:
                    raise Refused("Indique le montant signé.")
                row["signed_on"] = old["signed_on"] or today().isoformat()
        signed = row.get("signed", old["signed"])
        if row.get("collected", (current or {}).get("collected", 0)) > row.get("invoiced", (current or {}).get("invoiced", 0)):
            raise Refused("Le montant encaissé dépasse le montant facturé.")
        if row.get("invoiced") and not signed:
            raise Refused("Indique d'abord le montant signé.")
        row["updated_at"] = now().isoformat()
        if current:
            await self.run(f"UPDATE dbv_opps SET {', '.join(f'{k} = ?' for k in row)} WHERE id = ?", (*row.values(), oid))
        else:
            if data.get("prospect_id"):
                p = await self.person(data["prospect_id"])
                row = {"company": p["company"], "contact": p["name"], "event": p["event"], **row, "prospect_id": p["id"]}
            if not row.get("company"):
                raise Refused("Indique le nom de l'entreprise.")
            oid = uuid.uuid4().hex
            row.update(id=oid, created_at=now().isoformat())
            await self.run(f"INSERT INTO dbv_opps ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        saved = next(o for o in await self.opps() if o["id"] == oid)
        if stage == "signe" and old["stage"] != "signe" and saved["prospect_id"]:
            await self.set_status(saved["prospect_id"], "client")
        return saved

    # ── Événements ──

    async def events(self) -> list[dict]:
        links = await self.rows(
            "SELECT l.*, c.name AS company, (SELECT p.id FROM prospects p WHERE p.company_id = l.company_id ORDER BY p.created_at LIMIT 1) "
            "AS prospect_id FROM dbv_event_links l JOIN companies c ON c.id = l.company_id ORDER BY c.name")
        opps, day = await self.opps(), today().isoformat()
        out = []
        for e in await self.rows("SELECT * FROM dbv_events"):
            e["links"] = [x for x in links if x["event_id"] == e["id"]]
            e["opps"] = [{k: o[k] for k in ("id", "company", "stage", "estimated", "signed")} for o in opps
                         if o["event"] and name_key(o["event"], event=True) == e["name_key"]]
            last = e["ends_on"] or e["starts_on"]
            e["state"] = "sans_date" if not last else "passe" if last < day else "a_venir"
            e["windows"] = []
            if e["state"] == "a_venir":
                start = date.fromisoformat(e["starts_on"])
                e["days_left"] = max(0, (start - today()).days)
                e["windows"] = [{"role": k, "from": (start - timedelta(days=r[1])).isoformat(),
                                 "open": (start - timedelta(days=r[1])).isoformat() <= day} for k, r in lib.EVENT_ROLES.items()]
            out.append(e)
        order = {"a_venir": 0, "sans_date": 1, "passe": 2}
        return sorted(out, key=lambda e: (order[e["state"]], e["starts_on"] or "9", e["name"].lower()))

    async def save_event(self, eid: str, data: dict) -> dict:
        d = {k: str(data[k] or "").strip()[:2000] for k in ("name", "city", "country", "venue", "notes") if k in data}
        d.update({k: web_url(data[k]) for k in ("site", "source_url") if k in data})
        d.update({k: parse_day(data[k]) for k in ("starts_on", "ends_on", "checked_on") if k in data})
        old = (await self.rows("SELECT * FROM dbv_events WHERE id = ?", (eid,)) or [{}])[0]
        if eid and not old:
            raise Refused("Cet événement n'existe plus.")
        both = {**old, **d}
        if not both.get("name") or not name_key(both["name"], event=True):
            raise Refused("Indique le nom de l'événement.")
        if both.get("ends_on") and (not both.get("starts_on") or both["ends_on"] < both["starts_on"]):
            raise Refused("La date de fin doit suivre la date de début.")
        d["name_key"], d["updated_at"] = name_key(both["name"], event=True), now().isoformat()
        if await self.rows("SELECT 1 FROM dbv_events WHERE name_key = ? AND id != ?", (d["name_key"], eid)):
            raise Refused("Cet événement existe déjà.")
        if eid:
            await self.run(f"UPDATE dbv_events SET {', '.join(f'{k} = ?' for k in d)} WHERE id = ?", (*d.values(), eid))
        else:
            eid = d["id"] = uuid.uuid4().hex
            d["created_at"] = d["updated_at"]
            await self.run(f"INSERT INTO dbv_events ({', '.join(d)}) VALUES ({', '.join('?' * len(d))})", tuple(d.values()))
        return next(e for e in await self.events() if e["id"] == eid)

    async def link_event(self, eid: str, pid: str, role: str, source_url: str = "") -> None:
        """Rattache l'entreprise de cette fiche. Une entreprise peut avoir plusieurs événements."""
        found = await self.rows("SELECT name FROM dbv_events WHERE id = ?", (eid,))
        if not found or role not in lib.EVENT_ROLES:
            raise Refused("Événement ou rôle inconnu.")
        p = await self.person(pid)
        if not p["company_id"]:
            raise Refused("Cette fiche n'a pas d'entreprise.")
        await self.run("INSERT OR IGNORE INTO dbv_event_links (event_id, company_id, role, source_url) VALUES (?, ?, ?, ?)",
                       (eid, p["company_id"], role, web_url(source_url)))
        if not p["event"]:
            await self._set(pid, event=found[0]["name"])

    async def unlink_event(self, eid: str, cid: str, role: str) -> None:
        await self.run("DELETE FROM dbv_event_links WHERE event_id = ? AND company_id = ? AND role = ?", (eid, cid, role))

    # ── Partenaires ──

    async def partners(self) -> list[dict]:
        opps, paid = await self.opps(), await self.rows("SELECT * FROM dbv_payouts ORDER BY paid_on DESC")
        out = []
        for p in await self.rows("SELECT * FROM dbv_partners ORDER BY name"):
            mine = [o for o in opps if o["partner"] and name_key(o["partner"]) == p["name_key"]]
            p["payouts"] = [x for x in paid if x["partner_id"] == p["id"]]
            p["opps"] = [{k: o[k] for k in ("id", "company", "stage", "estimated", "signed", "collected")} for o in mine]
            p["signed"] = round(sum(o["signed"] for o in mine if o["stage"] == "signe"), 2)
            p["collected"] = round(sum(o["collected"] for o in mine), 2)
            p["due"] = round(sum(o["money"]["commission_due"] for o in mine), 2)
            p["paid"] = round(sum(x["amount"] for x in p["payouts"]), 2)
            p["left"] = round(p["due"] - p["paid"], 2)
            p["margin"] = round(sum((o["money"]["real"] or o["money"]["planned"])["economic"] for o in mine if o["stage"] == "signe"), 2)
            out.append(p)
        return out

    async def save_partner(self, pid: str, data: dict) -> dict:
        d = {k: str(data[k] or "").strip()[:2000] for k in ("name", "contact", "email", "phone", "contract_note", "notes") if k in data}
        d.update({k: parse_day(data[k]) for k in ("contract_on", "next_on") if k in data})
        if data.get("model"):
            if data["model"] not in lib.PARTNER_MODELS:
                raise Refused("Modèle de partenariat inconnu.")
            d["model"] = data["model"]
        if data.get("commission_pct") not in (None, ""):
            d["commission_pct"] = number(data["commission_pct"], high=100)
        elif not pid:
            d["commission_pct"] = (await self.config())["commission_pct"] if d.get("model", "apporteur") == "apporteur" else 0
        old = (await self.rows("SELECT * FROM dbv_partners WHERE id = ?", (pid,)) or [{}])[0]
        if pid and not old:
            raise Refused("Ce partenaire n'existe plus.")
        d["name_key"], d["updated_at"] = name_key(d.get("name", old.get("name"))), now().isoformat()
        if not d["name_key"]:
            raise Refused("Indique le nom du partenaire.")
        if await self.rows("SELECT 1 FROM dbv_partners WHERE name_key = ? AND id != ?", (d["name_key"], pid)):
            raise Refused("Ce partenaire existe déjà.")
        if pid:
            if d["name_key"] != old["name_key"]:   # ses affaires le suivent
                for o in await self.opps():
                    if o["partner"] and name_key(o["partner"]) == old["name_key"]:
                        await self.run("UPDATE dbv_opps SET partner = ? WHERE id = ?", (d["name"], o["id"]))
            await self.run(f"UPDATE dbv_partners SET {', '.join(f'{k} = ?' for k in d)} WHERE id = ?", (*d.values(), pid))
        else:
            pid = d["id"] = uuid.uuid4().hex
            d["created_at"] = d["updated_at"]
            await self.run(f"INSERT INTO dbv_partners ({', '.join(d)}) VALUES ({', '.join('?' * len(d))})", tuple(d.values()))
        return next(p for p in await self.partners() if p["id"] == pid)

    async def pay_partner(self, pid: str, amount, on: str, note: str) -> dict:
        """Note une commission qu'Elias a déjà versée. Le logiciel ne paie rien."""
        p = next((x for x in await self.partners() if x["id"] == pid), None)
        if p is None:
            raise Refused("Ce partenaire n'existe plus.")
        value = number(amount)
        if value <= 0 or value > p["left"] + 0.01:
            raise Refused("Le montant doit être entre 0 et la commission restant due.")
        await self.run("INSERT INTO dbv_payouts (id, partner_id, amount, paid_on, note) VALUES (?, ?, ?, ?, ?)",
                       (uuid.uuid4().hex, pid, value, parse_day(on) or today().isoformat(), note[:500]))
        return next(x for x in await self.partners() if x["id"] == pid)

    # ── Demande de suppression (RGPD) ──

    async def forget(self, pid: str) -> None:
        """Efface la personne et ses échanges. Son opposition éventuelle reste, seule."""
        p = await self.person(pid)
        async with self.db() as db:
            for table in ("dbv_tasks", "dbv_log", "dbv_prospects", "outbox", "conversations", "meetings", "stage_events", "observations"):
                await db.execute(f"DELETE FROM {table} WHERE prospect_id = ?", (pid,))
            await db.execute("UPDATE dbv_opps SET contact = '', prospect_id = '' WHERE prospect_id = ?", (pid,))
            # Les événements internes de Sellbird recopient le nom et l'email.
            await db.execute("DELETE FROM events WHERE payload_json LIKE ?", (f'%"{pid}"%',))
            await db.execute("DELETE FROM actions WHERE details_json LIKE ?", (f'%"{pid}"%',))
            await db.execute("DELETE FROM prospects WHERE id = ?", (pid,))
            await db.commit()
        if p["company_id"] and not await self.rows("SELECT 1 FROM prospects WHERE company_id = ?", (p["company_id"],)):
            await self.run("DELETE FROM dbv_event_links WHERE company_id = ?", (p["company_id"],))
            await self.run("DELETE FROM companies WHERE id = ?", (p["company_id"],))

    # ── Chiffres et exports ──

    async def report(self) -> dict:
        """Le bilan de la semaine, avec la précédente et quoi faire ensuite. Que des chiffres constatés."""
        monday = today() - timedelta(days=today().weekday())
        this = await self.stats(monday.isoformat(), today().isoformat())
        last = await self.stats((monday - timedelta(days=7)).isoformat(), (monday - timedelta(days=1)).isoformat())
        cfg, todo = await self.config(), []
        late = (await self.rows("SELECT COUNT(*) AS n FROM dbv_tasks WHERE status = 'open' AND due_on < ?", (today().isoformat(),)))[0]["n"]
        goal = sum(q[1] for q in cfg["quotas"].values()) * min(5, today().weekday() + 1)
        if late:
            todo.append(f"{late} action{'s sont' if late > 1 else ' est'} en retard.")
        if this["calls"] < goal / 2:
            todo.append(f"{this['calls']} appels sur {goal} prévus : c'est le premier levier.")
        quotes = [o for o in await self.opps() if o["stage"] in ("devis", "nego")]
        if quotes:
            todo.append(f"{len(quotes)} devis en attente, pour {round(sum(o['estimated'] for o in quotes))} € HT.")
        due = round(sum(max(0, p["left"]) for p in await self.partners()), 2)
        if due:
            todo.append(f"{due:.0f} € de commissions à verser.")
        return {"this": this, "last": last, "todo": todo}

    async def stats(self, start: str, end: str) -> dict:
        start, end = parse_day(start), parse_day(end)
        logs = await self.rows("SELECT prospect_id, kind, result, category, first FROM dbv_log WHERE day BETWEEN ? AND ?", (start, end))
        count = lambda f: sum(1 for r in logs if f(r))   # noqa: E731
        contact = [r for r in logs if r["kind"] in ("email", "call")]
        opps = await self.opps()
        signed = [o for o in opps if o["stage"] == "signe" and start <= o["signed_on"] <= end]
        cfg = await self.config()
        return {"people": len({r["prospect_id"] for r in contact}), "interactions": len(contact),
                "emails": count(lambda r: r["kind"] == "email" and r["first"]),
                "follow": count(lambda r: r["kind"] == "email" and not r["first"]),
                "calls": count(lambda r: r["kind"] == "call"),
                "reached": count(lambda r: r["kind"] == "call" and r["result"] not in ("no_answer", "voicemail", "bad_contact")),
                "replies": count(lambda r: r["kind"] == "reply"),
                "meetings": count(lambda r: r["kind"] == "call" and r["result"] == "meeting"),
                "oppositions": count(lambda r: r["kind"] == "opposition"),
                "by_category": {label[0]: n for key, label in lib.CATEGORIES.items()
                                if (n := len({r["prospect_id"] for r in contact if r["category"] == key}))},
                "opps_created": sum(1 for o in opps if start <= o["created_at"][:10] <= end),
                "forecast": round(sum(o["estimated"] * o["probability"] / 100 for o in opps if o["stage"] not in ("signe", "perdu")), 2),
                "signed": round(sum(o["signed"] for o in signed), 2),
                "signed_invoiced": round(sum(o["invoiced"] for o in signed), 2),
                "signed_collected": round(sum(o["collected"] for o in signed), 2),
                "monthly_target": cfg["monthly_target"], "annual_target": cfg["annual_target"]}
