"""Le travail du studio : projets, dates, paiements, tâches, rendez-vous, tableau de bord.

S'ajoute au suivi commercial (store.py). Règles tenues ici :
- l'argent d'une affaire est dans son opportunité, et nulle part ailleurs. Un projet
  a toujours une opportunité, une seule : le chiffre d'affaires ne peut pas compter deux fois ;
- quand un projet existe, « facturé » et « encaissé » sont la somme de ses échéances ;
- les relances commerciales sont montrées avec les tâches, jamais recopiées.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import date, datetime, timedelta

from dbvision import library as lib
from dbvision import store as st
from dbvision.store import Refused, Store, name_key, number, parse_day, web_url

SCHEMA = """
CREATE TABLE IF NOT EXISTS dbv_projects (id TEXT PRIMARY KEY, ref TEXT NOT NULL UNIQUE, opp_id TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL, status TEXT DEFAULT 'confirme', location TEXT DEFAULT '', brief TEXT DEFAULT '', gear TEXT DEFAULT '',
  lists_json TEXT DEFAULT '{}', created_at TEXT DEFAULT '', updated_at TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS dbv_dates (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL, label TEXT DEFAULT '',
  on_day TEXT NOT NULL, at_time TEXT DEFAULT '', done INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_dbv_dates ON dbv_dates(project_id, on_day);
CREATE TABLE IF NOT EXISTS dbv_payments (id TEXT PRIMARY KEY, opp_id TEXT NOT NULL, label TEXT DEFAULT '', amount REAL NOT NULL,
  due_on TEXT DEFAULT '', invoiced_on TEXT DEFAULT '', paid_on TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_dbv_payments ON dbv_payments(opp_id);
CREATE TABLE IF NOT EXISTS dbv_project_log (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT DEFAULT 'auto', text TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS dbv_todos (id TEXT PRIMARY KEY, title TEXT NOT NULL, detail TEXT DEFAULT '', due_on TEXT DEFAULT '',
  priority TEXT DEFAULT 'normale', status TEXT DEFAULT 'a_faire', category TEXT DEFAULT '', assignee TEXT DEFAULT '',
  project_id TEXT DEFAULT '', prospect_id TEXT DEFAULT '', routine TEXT DEFAULT '', period TEXT DEFAULT '',
  created_at TEXT DEFAULT '', done_at TEXT DEFAULT '');
CREATE UNIQUE INDEX IF NOT EXISTS uq_dbv_todos_routine ON dbv_todos(routine, period) WHERE routine != '';
CREATE INDEX IF NOT EXISTS idx_dbv_todos ON dbv_todos(status, due_on);
CREATE TABLE IF NOT EXISTS dbv_reviews (id TEXT PRIMARY KEY, project_id TEXT DEFAULT '', prospect_id TEXT DEFAULT '', name TEXT NOT NULL,
  phone TEXT DEFAULT '', email TEXT DEFAULT '', tone TEXT DEFAULT '', due_on TEXT NOT NULL, status TEXT DEFAULT 'a_envoyer',
  notified_on TEXT DEFAULT '', sent_on TEXT DEFAULT '', created_at TEXT DEFAULT '');
CREATE UNIQUE INDEX IF NOT EXISTS uq_dbv_reviews ON dbv_reviews(project_id) WHERE project_id != '';
CREATE TABLE IF NOT EXISTS dbv_push (endpoint TEXT PRIMARY KEY, created_at TEXT DEFAULT '');
"""
UNDO_KEY = "dbvision.voice-undo"   # dernière demande au micro (voice.py)
OVER = ("livre", "cloture", "annule")   # le travail est fini : le projet n'est plus « en cours »
LISTS = ("checklist", "livrables", "liens", "equipe")


def new_id() -> str:
    return uuid.uuid4().hex


def clean(value, size: int = 300) -> str:
    return str(value or "").strip()[:size]


def due_period(rhythm: str, day: int) -> str:
    """La dernière date où une tâche récurrente devait apparaître."""
    now = st.today()
    if rhythm == "semaine":
        return (now - timedelta(days=(now.weekday() - day) % 7)).isoformat()
    this = now.replace(day=day)
    return (this if this <= now else (now.replace(day=1) - timedelta(days=1)).replace(day=day)).isoformat()


class Work(Store):
    async def ready(self) -> "Work":
        await super().ready()
        async with self.db() as db:
            await db.executescript(SCHEMA)
            await db.commit()
        return self

    async def one(self, table: str, key: str, message: str) -> dict:
        found = await self.rows(f"SELECT * FROM {table} WHERE id = ?", (key,))
        if not found:
            raise Refused(message)
        return found[0]

    async def put(self, table: str, row: dict, key: str = "") -> str:
        if key:
            if row:
                await self.run(f"UPDATE {table} SET {', '.join(f'{k} = ?' for k in row)} WHERE id = ?", (*row.values(), key))
            return key
        row = {"id": new_id(), **row}
        await self.run(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        return row["id"]

    # ── Réglages : étapes des projets et tâches récurrentes ──

    async def save_config(self, new: dict) -> dict:
        new, special = dict(new), {}
        if "project_statuses" in new:
            special["project_statuses"] = await self._statuses(new.pop("project_statuses"))
        if "routines" in new:
            special["routines"] = self._routines(new.pop("routines"))
        await super().save_config(new)
        if special:
            saved = await self._saved(st.CONFIG_KEY)
            await self.state.set_setting(st.CONFIG_KEY, json.dumps({**saved, **special}, ensure_ascii=False))
        return await self.config()

    async def _statuses(self, rows) -> list:
        built_in, out = {k for k, _ in lib.DEFAULTS["project_statuses"]}, []
        for row in rows or []:
            key, label = clean(row[0], 60), clean(row[1], 40)
            if not label:
                if key in built_in:
                    raise Refused("Cette étape est nécessaire au logiciel : tu peux la renommer, pas la supprimer.")
                continue
            out.append([key or "e_" + new_id()[:8], label])
        keys = [k for k, _ in out]
        if len(set(keys)) != len(keys) or not built_in <= set(keys):
            raise Refused("Il manque une étape nécessaire au logiciel.")
        used = {r["status"] for r in await self.rows("SELECT DISTINCT status FROM dbv_projects")}
        if used - set(keys):
            raise Refused("Un projet utilise encore cette étape : déplace-le d'abord.")
        return out

    def _routines(self, rows) -> list:
        out = []
        for r in rows or []:
            title = clean(r.get("title"), 200)
            if not title:
                continue
            rhythm = "mois" if r.get("rhythm") == "mois" else "semaine"
            day = int(number(r.get("day")))
            if not (1 <= day <= 28 if rhythm == "mois" else 0 <= day <= 6):
                raise Refused("Pour une tâche du mois, choisis un jour entre 1 et 28.")
            out.append({"key": clean(r.get("key"), 40) or new_id()[:12], "title": title, "rhythm": rhythm, "day": day,
                        "category": r.get("category") if r.get("category") in lib.TODO_CATEGORIES else "administration",
                        "on": int(bool(number(r.get("on"))))})
        return out

    # ── Projets ──

    async def projects(self) -> list[dict]:
        opps = {o["id"]: o for o in await self.opps()}
        dates = await self.rows("SELECT * FROM dbv_dates ORDER BY on_day, at_time")
        pays = await self.rows("SELECT * FROM dbv_payments ORDER BY due_on = '', due_on, rowid")
        todos = await self.rows("SELECT project_id, COUNT(*) AS n FROM dbv_todos WHERE status != 'termine' AND project_id != '' GROUP BY project_id")
        left, day, out = {t["project_id"]: t["n"] for t in todos}, st.today().isoformat(), []
        for p in await self.rows("SELECT * FROM dbv_projects ORDER BY created_at DESC, rowid DESC"):
            o = opps[p["opp_id"]]
            p["lists"] = {**{k: [] for k in LISTS}, **json.loads(p.pop("lists_json") or "{}")}
            p.update({k: o[k] for k in ("company", "contact", "event", "service", "partner", "commission_pct", "prospect_id", "notes",
                                        "signed", "estimated", "signed_on", "invoiced", "collected", "planned", "real", "hours_planned", "hours_real", "money")})
            p["dates"] = [d for d in dates if d["project_id"] == p["id"]]
            p["payments"] = [{**x, "late": bool(x["due_on"] and x["due_on"] < day and not x["paid_on"])} for x in pays if x["opp_id"] == p["opp_id"]]
            p["next"] = None if p["status"] in ("cloture", "annule") else next((d for d in p["dates"] if not d["done"]), None)
            p["open_todos"], p["active"] = left.get(p["id"], 0), p["status"] not in OVER
            p["left"] = round(max(0, p["signed"] - p["collected"]), 2)
            out.append(p)
        return out

    async def project(self, pid: str) -> dict:
        p = next((x for x in await self.projects() if x["id"] == pid), None)
        if p is None:
            raise Refused("Ce projet n'existe plus.")
        p["todos"] = await self.rows("SELECT * FROM dbv_todos WHERE project_id = ? ORDER BY status = 'termine', due_on = '', due_on, created_at", (pid,))
        p["log"] = await self.rows("SELECT kind, text, at FROM dbv_project_log WHERE project_id = ? ORDER BY at DESC, rowid DESC", (pid,))
        p["history"] = await self.rows("SELECT id, kind, result, note, subject, at FROM dbv_log WHERE prospect_id = ? AND prospect_id != '' ORDER BY at DESC, rowid DESC", (p["prospect_id"],))
        return p

    async def note_project(self, pid: str, text: str, kind: str = "auto") -> None:
        await self.put("dbv_project_log", {"project_id": pid, "kind": kind, "text": text, "at": st.now().isoformat()})

    async def _status(self, key) -> str:
        labels = dict((await self.config())["project_statuses"])
        if key not in labels:
            raise Refused("Étape inconnue.")
        return labels[key]

    async def create_project(self, data: dict) -> dict:
        """Depuis une opportunité signée (``opp_id``), ou directement pour un client."""
        oid = clean(data.get("opp_id"), 64)
        price, deposit = number(data.get("signed")), number(data.get("deposit"))
        shoot, due = parse_day(data.get("shoot_on")), parse_day(data.get("deposit_on"))
        if oid:
            opp = next((o for o in await self.opps() if o["id"] == oid), None)
            if opp is None:
                raise Refused("Cette opportunité n'existe plus.")
            if done := await self.rows("SELECT id FROM dbv_projects WHERE opp_id = ?", (oid,)):
                return await self.project(done[0]["id"])   # déjà converti : jamais deux projets
            if opp["stage"] != "signe":
                raise Refused("Passe d'abord l'opportunité à l'étape « Signé ».")
            price = opp["signed"]
        if deposit > price:
            raise Refused("L'acompte dépasse le prix vendu.")
        name = clean(data.get("name"), 200)
        if not name and not oid:
            raise Refused("Indique le nom du projet.")
        if not oid:
            opp = await self.save_opp("", {k: data[k] for k in ("company", "contact", "service", "event", "prospect_id") if data.get(k)})
            oid = opp["id"]
            await self.put("dbv_opps", {"stage": "signe", "probability": 100, "signed": price, "estimated": price, "signed_on": st.today().isoformat()}, oid)
            if opp["prospect_id"]:
                await self.set_status(opp["prospect_id"], "client")
        elif data.get("service"):
            await self.put("dbv_opps", {"service": clean(data["service"])}, oid)
        name = name or " · ".join(x for x in (opp["event"] or opp["service"], opp["company"]) if x)[:200]
        year, now = st.today().year, st.now().isoformat()
        last = [int(r["ref"].rsplit("-", 1)[1]) for r in await self.rows("SELECT ref FROM dbv_projects WHERE ref LIKE ?", (f"EK-{year}-%",))]
        pid = await self.put("dbv_projects", {"ref": f"EK-{year}-{max(last, default=0) + 1:03d}", "opp_id": oid, "name": name,
                                              "location": clean(data.get("location")), "brief": clean(data.get("brief"), 8000),
                                              "created_at": now, "updated_at": now})
        if opp["invoiced"] or opp["collected"]:   # les totaux déjà saisis deviennent des échéances
            on = (opp["updated_at"] or now)[:10]
            if opp["collected"]:
                await self.put("dbv_payments", {"opp_id": oid, "label": "Déjà encaissé (date à vérifier)", "amount": opp["collected"], "invoiced_on": on, "paid_on": on})
            if (rest := round(opp["invoiced"] - opp["collected"], 2)) > 0:
                await self.put("dbv_payments", {"opp_id": oid, "label": "Déjà facturé (date à vérifier)", "amount": rest, "invoiced_on": on})
        elif deposit:
            await self.put("dbv_payments", {"opp_id": oid, "label": "Acompte", "amount": deposit, "due_on": due})
        if shoot:
            await self.put("dbv_dates", {"project_id": pid, "kind": "mise_en_ligne", "on_day": shoot})
        await self.note_project(pid, "Projet créé" + (" depuis l'opportunité signée." if data.get("opp_id") else "."))
        return await self.project(pid)

    async def save_project(self, pid: str, data: dict) -> dict:
        p = await self.project(pid)
        row = {k: clean(data[k], n) for k, n in (("name", 200), ("location", 300), ("brief", 8000), ("gear", 4000)) if k in data}
        if "name" in row and not row["name"]:
            raise Refused("Indique le nom du projet.")
        status = data.get("status") or p["status"]
        label = await self._status(status)
        money = {k: data[k] for k in ("company", "contact", "event", "service", "partner", "commission_pct", "signed", "planned", "real",
                                      "hours_planned", "hours_real", "notes") if k in data}
        if money:
            if "company" in money and not clean(money["company"]):
                raise Refused("Indique le client.")
            await self.save_opp(p["opp_id"], money)
        if status != p["status"]:
            row["status"] = status
            if "annule" in (status, p["status"]):   # une affaire annulée ne compte plus dans le signé
                off = status == "annule"
                await self.put("dbv_opps", {"stage": "perdu" if off else "signe", "probability": 0 if off else 100}, p["opp_id"])
            await self.note_project(pid, f"Étape : {label}")
            await self._plan_review(p, status)
        await self.put("dbv_projects", {**row, "updated_at": st.now().isoformat()}, pid)
        return await self.project(pid)

    async def _plan_review(self, p: dict, status: str) -> None:
        """Projet livré : une demande d'avis, une seule, quelques jours plus tard. Livré par erreur : elle disparaît."""
        cfg = await self.config()
        if status not in ("livre", "cloture"):
            await self.run("DELETE FROM dbv_reviews WHERE project_id = ? AND status = 'a_envoyer'", (p["id"],))
        elif cfg["review_on"]:
            who = await self.rows("SELECT email FROM prospects WHERE id = ?", (p["prospect_id"],)) if p["prospect_id"] else []
            person = await self.person(p["prospect_id"]) if who else {}
            due = st.workday(st.today() + timedelta(days=int(cfg["review_days"])))
            while due in st.holidays(due.year):
                due = st.workday(due + timedelta(days=1))
            await self.run("INSERT OR IGNORE INTO dbv_reviews (id, project_id, prospect_id, name, phone, email, due_on, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (new_id(), p["id"], p["prospect_id"], p["contact"] or p["company"], person.get("call_phone") or "", person.get("email") or "",
                            due.isoformat(), st.now().isoformat()))

    async def save_opp(self, oid: str, data: dict) -> dict:
        linked = await self.rows("SELECT id, status FROM dbv_projects WHERE opp_id = ?", (oid,)) if oid else []
        if linked:
            data = {k: v for k, v in data.items() if k not in ("invoiced", "collected")}   # viennent des échéances
            now = await self.one("dbv_opps", oid, "Cette opportunité n'existe plus.")
            if data.get("stage") and data["stage"] != now["stage"]:
                raise Refused("Cette affaire a un projet : change son étape depuis le projet.")
            if "signed" in data:
                total = (await self.rows("SELECT COALESCE(SUM(amount), 0) AS n FROM dbv_payments WHERE opp_id = ?", (oid,)))[0]["n"]
                if number(data["signed"]) < total - 0.005:
                    raise Refused("Les échéances de paiement dépassent ce prix : corrige-les d'abord.")
        return await super().save_opp(oid, data)

    async def opps(self) -> list[dict]:
        linked = {r["opp_id"]: r["id"] for r in await self.rows("SELECT id, opp_id FROM dbv_projects")}
        return [{**o, "project_id": linked.get(o["id"], "")} for o in await super().opps()]

    # ── Dates, paiements, listes ──

    async def save_date(self, pid: str, data: dict) -> dict:
        await self.project(pid)
        kind, on, key = data.get("kind"), parse_day(data.get("on_day")), clean(data.get("id"), 64)
        if kind not in lib.DATE_KINDS:
            raise Refused("Choisis le type de date.")
        if not on:
            raise Refused("Choisis une date.")
        at = clean(data.get("at_time"), 5)
        if at:
            try:
                datetime.strptime(at, "%H:%M")
            except ValueError:
                raise Refused("L'heure n'est pas valide.") from None
        if key and (await self.one("dbv_dates", key, "Cette date n'existe plus."))["project_id"] != pid:
            raise Refused("Cette date n'existe plus.")
        await self.put("dbv_dates", {"project_id": pid, "kind": kind, "label": clean(data.get("label"), 120), "on_day": on, "at_time": at}, key)
        return await self.project(pid)

    async def date_action(self, pid: str, data: dict) -> dict:
        d = await self.one("dbv_dates", clean(data.get("id"), 64), "Cette date n'existe plus.")
        if d["project_id"] != pid:
            raise Refused("Cette date n'existe plus.")
        if data.get("do") == "remove":
            await self.run("DELETE FROM dbv_dates WHERE id = ?", (d["id"],))
        else:
            await self.put("dbv_dates", {"done": int(not d["done"])}, d["id"])
        return await self.project(pid)

    async def save_payment(self, pid: str, data: dict) -> dict:
        p, key = await self.project(pid), clean(data.get("id"), 64)
        old = next((x for x in p["payments"] if x["id"] == key), None)
        if key and old is None:
            raise Refused("Cette échéance n'existe plus.")
        amount = number(data.get("amount"))
        if not amount:
            raise Refused("Indique le montant.")
        if sum(x["amount"] for x in p["payments"] if x["id"] != key) + amount > p["signed"] + 0.005:
            raise Refused("Le total des échéances dépasse le prix vendu : corrige d'abord le prix du projet.")
        row = {"opp_id": p["opp_id"], "label": clean(data.get("label"), 120) or "Paiement", "amount": amount,
               **{k: parse_day(data.get(k)) for k in ("due_on", "invoiced_on", "paid_on")}}
        if max(row["paid_on"], row["invoiced_on"]) > st.today().isoformat():
            raise Refused("Une date de facture ou de paiement ne peut pas être dans le futur.")
        await self.put("dbv_payments", row, key)
        if row["paid_on"] and not (old or {}).get("paid_on"):
            await self.note_project(pid, f"Encaissé : {amount:.2f} € HT ({row['label']})".replace(".", ","))
        return await self._totals(pid, p["opp_id"])

    async def remove_payment(self, pid: str, data: dict) -> dict:
        p = await self.project(pid)
        await self.run("DELETE FROM dbv_payments WHERE id = ? AND opp_id = ?", (clean(data.get("id"), 64), p["opp_id"]))
        return await self._totals(pid, p["opp_id"])

    async def _totals(self, pid: str, oid: str) -> dict:
        rows = await self.rows("SELECT * FROM dbv_payments WHERE opp_id = ?", (oid,))
        await self.put("dbv_opps", {"invoiced": round(sum(x["amount"] for x in rows if x["invoiced_on"] or x["paid_on"]), 2),
                                    "collected": round(sum(x["amount"] for x in rows if x["paid_on"]), 2)}, oid)
        return await self.project(pid)

    async def list_action(self, pid: str, data: dict) -> dict:
        """Checklist, livrables, liens et équipe : ajouter, cocher, retirer."""
        p, name, do = await self.project(pid), data.get("list"), data.get("do")
        if name not in LISTS:
            raise Refused("Liste inconnue.")
        lists = p["lists"]
        if do == "add":
            line = {"id": new_id()[:12], "text": clean(data.get("text")), "done": 0}
            if name == "liens":
                line["url"] = web_url(data.get("url"))
                line["text"] = line["text"] or line["url"]
            if name == "equipe":
                line["role"] = clean(data.get("role"), 80)
            if not line["text"]:
                raise Refused("Écris quelque chose à ajouter.")
            if len(lists[name]) >= 100:
                raise Refused("Cette liste est pleine.")
            lists[name].append(line)
        else:
            line = next((x for x in lists[name] if x["id"] == data.get("id")), None)
            if line is None:
                raise Refused("Cette ligne n'existe plus.")
            if do == "remove":
                lists[name].remove(line)
            else:
                line["done"] = int(not line["done"])
        await self.put("dbv_projects", {"lists_json": json.dumps(lists, ensure_ascii=False)}, pid)
        return await self.project(pid)

    async def add_project_note(self, pid: str, data: dict) -> dict:
        await self.project(pid)
        if not (text := clean(data.get("text"), 4000)):
            raise Refused("La note est vide.")
        await self.note_project(pid, text, "note")
        return await self.project(pid)

    # ── Tâches ──

    async def make_routines(self) -> None:
        for r in (await self.config())["routines"]:
            if not r["on"]:
                continue
            period = due_period(r["rhythm"], r["day"])
            # Une seule à la fois : tant que l'ancienne n'est pas faite, pas de nouvelle.
            if await self.rows("SELECT 1 FROM dbv_todos WHERE routine = ? AND (status != 'termine' OR period >= ?)", (r["key"], period)):
                continue
            await self.run("INSERT OR IGNORE INTO dbv_todos (id, title, due_on, category, routine, period, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (new_id(), r["title"], st.today().isoformat(), r["category"], r["key"], period, st.now().isoformat()))

    async def todos(self) -> dict:
        """Toutes les choses à faire. Les actions commerciales sont lues dans leur propre table."""
        await self.make_routines()
        day = st.today().isoformat()
        people = {p["id"]: p for p in await self.people()}
        await self.sync(list(people.values()))
        projects = {p["id"]: p for p in await self.projects()}
        contacted = {r["prospect_id"] for r in await self.rows("SELECT DISTINCT prospect_id FROM dbv_log WHERE kind IN ('email', 'call')")}
        who = lambda i: (people[i]["company"] or people[i]["name"]) if i in people else ""   # noqa: E731
        items, batch = [], {"emails": 0, "calls": 0}
        for t in await self.rows("SELECT * FROM dbv_todos WHERE status != 'termine' ORDER BY created_at"):
            p = projects.get(t["project_id"])
            if p and p["status"] == "annule":
                continue
            items.append({**t, "source": "todo", "project": p["name"] if p else "", "person": who(t["prospect_id"])})
        for t in await self.rows("SELECT * FROM dbv_tasks WHERE status = 'open' ORDER BY created_at"):
            if t["prospect_id"] and t["prospect_id"] not in people:
                continue
            if t["kind"] in ("email", "call") and t["prospect_id"] not in contacted and t["due_on"] <= day:
                batch["calls" if t["kind"] == "call" else "emails"] += 1   # les premiers contacts se font dans « Aujourd'hui »
                continue
            title = t["title"] or {"email": "Relance par email", "call": "Appel", "reactivation": "Reprendre contact"}[t["kind"]]
            items.append({"source": "task", "kind": t["kind"], "id": t["id"], "title": title, "due_on": t["due_on"], "priority": "normale",
                          "category": "commercial", "prospect_id": t["prospect_id"], "person": who(t["prospect_id"])})
        for o in await self.opps():
            if o["stage"] not in ("signe", "perdu") and o["next_on"]:
                items.append({"source": "opp", "id": o["id"], "title": o["next_action"] or "Suivre l'opportunité", "due_on": o["next_on"],
                              "priority": "normale", "category": "commercial", "person": o["company"]})
        for p in await self.partners():
            if p["next_on"]:
                items.append({"source": "partner", "id": p["id"], "title": "Reprendre contact", "due_on": p["next_on"],
                              "priority": "normale", "category": "commercial", "person": p["name"]})
        rank = list(lib.PRIORITIES)
        for x in items:
            x["when"] = "sans_date" if not x["due_on"] else "retard" if x["due_on"] < day else "aujourdhui" if x["due_on"] == day else "a_venir"
        items.sort(key=lambda x: (x["due_on"] == "", x["due_on"], rank.index(x["priority"])))
        done = await self.rows("SELECT id, title, category, done_at, project_id FROM dbv_todos WHERE status = 'termine' ORDER BY done_at DESC LIMIT 100")
        return {"items": items, "batch": batch, "done": [{**d, "project": projects[d["project_id"]]["name"] if d["project_id"] in projects else ""} for d in done]}

    async def save_todo(self, tid: str, data: dict) -> dict:
        if tid:
            await self.one("dbv_todos", tid, "Cette tâche n'existe plus.")
        row = {k: clean(data[k], n) for k, n in (("title", 300), ("detail", 4000), ("assignee", 120), ("project_id", 64), ("prospect_id", 64)) if k in data}
        if (not tid or "title" in row) and not row.get("title"):
            raise Refused("Écris ce qu'il y a à faire.")
        if "due_on" in data:
            row["due_on"] = parse_day(data["due_on"])
        for k, known in (("priority", lib.PRIORITIES), ("status", lib.TODO_STATUSES), ("category", {"": "", **lib.TODO_CATEGORIES})):
            if k in data:
                if data[k] not in known:
                    raise Refused("Ce choix n'existe pas.")
                row[k] = data[k]
        if row.get("project_id"):
            await self.one("dbv_projects", row["project_id"], "Ce projet n'existe plus.")
        if row.get("prospect_id"):
            await self.person(row["prospect_id"])
        if "status" in row:
            row["done_at"] = st.now().isoformat() if row["status"] == "termine" else ""
        if not tid:
            row["created_at"] = st.now().isoformat()
        return await self.one("dbv_todos", await self.put("dbv_todos", row, tid), "Cette tâche n'existe plus.")

    async def todo_action(self, tid: str, action: str, data: dict) -> None:
        t = await self.one("dbv_todos", tid, "Cette tâche n'existe plus.")
        if action in ("done", "reopen"):
            await self.save_todo(tid, {"status": "termine" if action == "done" else "a_faire"})
        elif action == "postpone":
            on = parse_day(data.get("on"), future=True)
            if not on:
                raise Refused("Choisis une date.")
            await self.put("dbv_todos", {"due_on": on}, tid)
        elif action == "remove":
            if t["routine"]:   # supprimée pour de bon : elle ne doit pas revenir
                await self.save_config({"routines": [r for r in (await self.config())["routines"] if r["key"] != t["routine"]]})
            await self.run("DELETE FROM dbv_todos WHERE id = ?", (tid,))
        else:
            raise Refused("Action inconnue.")

    # ── Rendez-vous ──

    async def meetings(self, start: str = "") -> list[dict]:
        people = {p["id"]: p for p in await self.people()}
        found = await self.rows("SELECT id, prospect_id, starts_at, note FROM meetings WHERE status = 'booked' AND starts_at >= ? ORDER BY starts_at", (start,))
        return [{**m, "person": people[m["prospect_id"]]["company"] or people[m["prospect_id"]]["name"] if m["prospect_id"] in people else ""} for m in found]

    async def save_meeting(self, mid: str, data: dict) -> None:
        try:
            at = datetime.fromisoformat(clean(data.get("at"), 20)).replace(tzinfo=None)
        except ValueError:
            raise Refused("Choisis la date et l'heure du rendez-vous.") from None
        if at < st.now():
            raise Refused("Le rendez-vous est dans le passé.")
        at, note, pid = at.isoformat(timespec="minutes"), clean(data.get("note"), 1000), clean(data.get("prospect_id"), 64)
        if mid:
            await self.one("meetings", mid, "Ce rendez-vous n'existe plus.")
            await self.put("meetings", {"starts_at": at, "note": note}, mid)
        elif pid:   # comme un rendez-vous pris au téléphone : la prospection de cette personne s'arrête
            p = await self.person(pid)
            if "all" in (blocked := await self.blocked(p)):
                raise Refused(blocked["all"])
            await self.state.record_booking(pid, starts_at=at, note=note)
            await self.stop(pid, "Rendez-vous obtenu")
            if p["status"] not in ("client", "partenaire"):
                await self._set(pid, status="discussion")
        else:
            if not note:
                raise Refused("Indique l'objet du rendez-vous ou choisis un contact.")
            await self.put("meetings", {"prospect_id": "", "starts_at": at, "note": note, "status": "booked"})

    async def cancel_meeting(self, mid: str) -> None:
        await self.one("meetings", mid, "Ce rendez-vous n'existe plus.")
        await self.put("meetings", {"status": "cancelled"}, mid)

    async def forget(self, pid: str) -> None:
        await super().forget(pid)
        await self.state.set_setting(UNDO_KEY, "")   # une fiche effacée ne doit pas pouvoir revenir
        await self.run("UPDATE dbv_todos SET prospect_id = '' WHERE prospect_id = ?", (pid,))
        await self.run("DELETE FROM dbv_reviews WHERE prospect_id = ?", (pid,))

    # ── Tableau de bord ──

    async def board(self) -> dict:
        now, cfg = st.today(), await self.config()
        day, month, year = now.isoformat(), now.isoformat()[:7], now.isoformat()[:4]
        opps, projects, todos = await self.opps(), await self.projects(), await self.todos()
        signed = [o for o in opps if o["stage"] == "signe"]
        paid = await self.rows("SELECT amount, paid_on FROM dbv_payments WHERE paid_on != ''")
        total = lambda rows, k: round(sum(r[k] for r in rows), 2)   # noqa: E731
        this_year = [o for o in signed if o["signed_on"][:4] == year]
        real = [o for o in this_year if o["money"]["real"]]
        quotes = [o for o in opps if o["stage"] in ("devis", "nego")]
        soon, line = (now + timedelta(days=30)).isoformat(), []
        for p in projects:
            if p["status"] == "annule":
                continue
            for d in p["dates"] if p["status"] != "cloture" else ():
                if not d["done"] and d["on_day"] <= soon:
                    line.append({"type": "date", "kind": d["kind"], "on": d["on_day"], "at": d["at_time"], "title": d["label"] or lib.DATE_KINDS[d["kind"]],
                                 "sub": p["name"], "id": p["id"]})
            for x in p["payments"]:
                if not x["paid_on"] and x["due_on"] and x["due_on"] <= soon:
                    line.append({"type": "payment", "on": x["due_on"], "title": x["label"], "sub": f"{p['company']} · {p['name']}", "amount": x["amount"], "id": p["id"]})
        for t in todos["items"]:
            # Une tâche ordinaire du jour est déjà dans « À faire », juste à côté.
            if t["due_on"] and (t["when"] == "retard" or t["when"] == "aujourdhui" and t["source"] != "todo" or t["priority"] == "haute" and t["due_on"] <= soon):
                line.append({"type": t["source"], "on": t["due_on"], "title": t["title"], "sub": t.get("project") or t["person"], "id": t["id"],
                             "kind": t.get("kind", ""), "person_id": t.get("prospect_id", "")})
        for m in await self.meetings(day):
            if m["starts_at"][:10] <= soon:
                line.append({"type": "meeting", "on": m["starts_at"][:10], "at": m["starts_at"][11:16], "title": m["person"] or m["note"],
                             "sub": m["note"] if m["person"] else "", "id": m["id"]})
        for x in line:
            x["late"] = x["on"] < day
        line.sort(key=lambda x: (x["on"], x.get("at") or "", x["title"]))
        counts = {r["k"]: r["n"] for r in await self.rows(
            "SELECT CASE WHEN kind = 'call' THEN 'calls' WHEN first THEN 'emails' ELSE 'follow' END AS k, COUNT(*) AS n "
            "FROM dbv_log WHERE day = ? AND kind IN ('email', 'call') GROUP BY k", (day,))}
        due = (await self.rows("SELECT COUNT(*) AS n FROM dbv_reviews WHERE status = 'a_envoyer' AND due_on <= ?", (day,)))[0]["n"]
        return {"day": day, "reviews": due, "splash": lib.SPLASHES[now.toordinal() % len(lib.SPLASHES)],
                "signed_month": total([o for o in signed if o["signed_on"][:7] == month], "signed"), "signed_year": total(this_year, "signed"),
                "collected_month": total([x for x in paid if x["paid_on"][:7] == month], "amount"),
                "collected_year": total([x for x in paid if x["paid_on"][:4] == year], "amount"),
                "undated": total([o for o in signed if not o["project_id"]], "collected"),
                "monthly_target": cfg["monthly_target"], "annual_target": cfg["annual_target"],
                "margin_planned": round(sum(o["money"]["planned"]["economic"] for o in this_year), 2),
                "margin_real": round(sum(o["money"]["real"]["economic"] for o in real), 2), "margin_real_count": len(real), "margin_count": len(this_year),
                "active": sum(p["active"] for p in projects), "quotes": total(quotes, "estimated"), "quotes_count": len(quotes),
                "to_convert": [{"id": o["id"], "company": o["company"], "signed": o["signed"]} for o in signed if not o["project_id"]],
                "projects": sorted(({"id": p["id"], "name": p["name"], "company": p["company"], "status": p["status"], "signed": p["signed"], "left": p["left"],
                                     "todos": p["open_todos"], "dates": [d for d in p["dates"] if not d["done"]]} for p in projects if p["active"]),
                                   key=lambda p: (not p["dates"], p["dates"][0]["on_day"] if p["dates"] else "", p["name"])),
                "line": line, "todos": [t for t in todos["items"] if t["source"] == "todo"][:25],
                "done": {"emails": 0, "calls": 0, "follow": 0, **counts},
                "targets": {"emails": sum(q[0] for q in cfg["quotas"].values()), "calls": sum(q[1] for q in cfg["quotas"].values())}}

    async def pulse(self) -> str:
        """Une empreinte des données : si elle change, l'écran ouvert se redessine."""
        mark = hashlib.sha256()
        async with self.db() as db:
            for table in ("dbv_prospects", "dbv_tasks", "dbv_log", "dbv_opps", "dbv_events", "dbv_event_links", "dbv_partners", "dbv_payouts", "dbv_runs",
                          "dbv_projects", "dbv_dates", "dbv_payments", "dbv_project_log", "dbv_todos", "dbv_reviews", "meetings", "prospects"):
                async with db.execute(f"SELECT * FROM {table}") as rows:
                    async for row in rows:
                        mark.update(repr(tuple(row)).encode())
                mark.update(table.encode())
        return mark.hexdigest()[:16]

    # ── Recherche ──

    async def search(self, text: str) -> list[dict]:
        words = name_key(text).split()
        if not words or len("".join(words)) < 2:
            return []
        found: dict[str, list] = {}

        def look(kind, rows, title, sub, *fields):
            for r in rows:
                if all(w in name_key(" ".join(str(r.get(f) or "") for f in fields)) for w in words):
                    found.setdefault(kind, []).append({"type": kind, "id": r["id"], "title": title(r), "sub": sub(r)})
        look("project", await self.projects(), lambda r: r["name"], lambda r: f"{r['ref']} · {r['company']}", "name", "ref", "company", "contact", "event", "location")
        look("person", await self.people(), lambda r: r["company"] or r["name"], lambda r: r["name"], "company", "name", "email", "title", "location")
        look("todo", await self.rows("SELECT * FROM dbv_todos WHERE status != 'termine'"), lambda r: r["title"], lambda r: "", "title", "detail", "assignee")
        look("opp", [o for o in await self.opps() if not o["project_id"]], lambda r: r["company"], lambda r: lib.STAGES[r["stage"]], "company", "contact", "event", "service")
        look("partner", await self.partners(), lambda r: r["name"], lambda r: r["contact"], "name", "contact", "email")
        look("event", await self.events(), lambda r: r["name"], lambda r: r["city"], "name", "city", "venue")
        return [x for rows in found.values() for x in rows[:6]]


def meta(cfg: dict) -> dict:
    return copy.deepcopy({"date_kinds": lib.DATE_KINDS, "priorities": lib.PRIORITIES, "todo_statuses": lib.TODO_STATUSES,
                          "todo_categories": lib.TODO_CATEGORIES, "services": lib.SERVICES, "project_statuses": cfg["project_statuses"]})
