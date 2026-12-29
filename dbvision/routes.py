"""Les routes du CRM (/api/dbv/*), derrière l'accès protégé de Sellbird."""

from __future__ import annotations

import csv
import io
import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from dbvision import library as lib
from dbvision import reviews as rev
from dbvision import voice as mic
from dbvision.store import STATUSES, Refused, today
from dbvision.work import Work
from dbvision.work import meta as work_meta

router = APIRouter(prefix="/api/dbv")


async def _store() -> Work:
    from sellbird import dashboard
    return await Work(str(dashboard.DB_PATH)).ready()


async def _body(request: Request) -> dict:
    try:
        data = await request.json()
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


async def _do(work):
    """Un refus devient un message clair ; le reste remonte comme une vraie erreur."""
    try:
        result = await work
    except Refused as e:
        return JSONResponse({"error": str(e)}, status_code=409)
    return {"ok": True} if result is None else result


@router.get("/meta")
async def meta():
    s = await _store()
    cfg = await s.config()
    return {**work_meta(cfg), "categories": {k: v[0] for k, v in lib.CATEGORIES.items()}, "groups": lib.GROUPS, "statuses": STATUSES,
            "stages": lib.STAGES, "costs": lib.COSTS, "results": lib.CALL_RESULTS,
            "roles": {k: v[0] for k, v in lib.EVENT_ROLES.items()}, "models": lib.PARTNER_MODELS, "config": cfg,
            "today": today().isoformat()}


@router.get("/board")
async def board():
    return await (await _store()).board()


@router.get("/pulse")
async def pulse():
    return {"mark": await (await _store()).pulse()}


@router.post("/search")
async def search(request: Request):
    return await (await _store()).search(str((await _body(request)).get("q") or "")[:100])


@router.get("/projects")
async def projects():
    return await (await _store()).projects()


@router.post("/projects")
async def add_project(request: Request):
    return await _do((await _store()).create_project(await _body(request)))


@router.get("/projects/{pid}")
async def project(pid: str):
    return await _do((await _store()).project(pid))


@router.post("/projects/{pid}")
async def edit_project(pid: str, request: Request):
    return await _do((await _store()).save_project(pid, await _body(request)))


@router.post("/projects/{pid}/{action}")
async def project_action(pid: str, action: str, request: Request):
    s, b = await _store(), await _body(request)
    work = {"date": s.save_date, "date-act": s.date_action, "payment": s.save_payment, "payment-remove": s.remove_payment,
            "list": s.list_action, "note": s.add_project_note}.get(action)
    if work is None:
        return JSONResponse({"error": "Action inconnue."}, status_code=404)
    return await _do(work(pid, b))


@router.post("/mic")
async def listen(request: Request):
    return await _do(mic.listen(await _store(), str((await _body(request)).get("text") or "")))


@router.post("/mic/undo")
async def mic_undo(request: Request):
    return await _do(mic.undo(await _store(), str((await _body(request)).get("id") or "")))


# Ce qu'un assistant peut enregistrer pour Elias. Le serveur refuse tout autre champ :
# les paiements et les coûts se notent à la main. Rien n'est écrit sans « confirm ».
VOICE = {"project": {"opp_id", "name", "company", "contact", "service", "event", "location", "brief", "signed", "shoot_on"},
         "project-edit": {"id", "name", "status", "location", "brief", "gear", "contact", "service"},
         "project-date": {"id", "kind", "on_day", "at_time", "label"},
         "meeting": {"id", "at", "note", "prospect_id"}, "meeting-cancel": {"id"},
         "opp": {"id", "prospect_id", "company", "stage", "estimated", "signed", "service", "event", "next_action", "next_on", "partner", "notes"}}


@router.post("/voice/{what}")
async def voice(what: str, request: Request):
    s, b = await _store(), await _body(request)
    confirm = b.pop("confirm", None) is True
    if what not in VOICE:
        return JSONResponse({"error": "Action inconnue."}, status_code=404)
    if set(b) - VOICE[what]:
        return JSONResponse({"error": "Ce champ se remplit à la main dans le logiciel, comme les paiements et les coûts."}, status_code=403)
    if what == "opp":
        return await _do(s.save_opp(str(b.pop("id", "") or ""), b))
    if not confirm:
        return {"enregistre": False, "a_relire_a_elias": b, "suite": "Relis ces informations à Elias. Après son oui, rappelle avec confirme = true."}
    key = str(b.pop("id", "") or "")
    if what == "project-edit" and b.get("status"):
        names = {label.lower(): k for k, label in (await s.config())["project_statuses"]}
        b["status"] = names.get(str(b["status"]).lower(), b["status"])
    work = {"project": lambda: s.create_project(b), "project-edit": lambda: s.save_project(key, b), "project-date": lambda: s.save_date(key, b),
            "meeting": lambda: s.save_meeting(key, b), "meeting-cancel": lambda: s.cancel_meeting(key)}[what]
    return await _do(work())


@router.get("/todos")
async def todos():
    return await (await _store()).todos()


@router.post("/todos")
async def add_todo(request: Request):
    return await _do((await _store()).save_todo("", await _body(request)))


@router.post("/todos/{tid}")
async def edit_todo(tid: str, request: Request):
    return await _do((await _store()).save_todo(tid, await _body(request)))


@router.post("/todos/{tid}/{action}")
async def todo_action(tid: str, action: str, request: Request):
    return await _do((await _store()).todo_action(tid, action, await _body(request)))


@router.get("/meetings")
async def meetings():
    return await (await _store()).meetings(today().isoformat())


@router.post("/meetings")
async def add_meeting(request: Request):
    return await _do((await _store()).save_meeting("", await _body(request)))


@router.post("/meetings/{mid}")
async def edit_meeting(mid: str, request: Request):
    return await _do((await _store()).save_meeting(mid, await _body(request)))


@router.post("/meetings/{mid}/cancel")
async def cancel_meeting(mid: str):
    return await _do((await _store()).cancel_meeting(mid))


async def _running(state: dict) -> dict:
    from sellbird.dashboard import _check_sellbird_pid
    return {**state, "running": _check_sellbird_pid() is not None}


@router.get("/day")
async def day():
    found = await (await _store()).day()
    return {**found, "sending": await _running(found["sending"])}


@router.get("/sending")
async def sending():
    return await _running(await (await _store()).sending())


@router.get("/people")
async def people():
    return await (await _store()).people()


@router.post("/people")
async def add_person(request: Request):
    return await _do((await _store()).save_person("", await _body(request)))


@router.get("/companies")
async def companies():
    return await (await _store()).lone_companies()


@router.post("/companies/{cid}")
async def adopt(cid: str, request: Request):
    return await _do((await _store()).adopt(cid, str((await _body(request)).get("category") or "")))


@router.get("/people/{pid}")
async def person(pid: str):
    return await _do((await _store()).sheet(pid))


@router.post("/people/{pid}")
async def edit_person(pid: str, request: Request):
    return await _do((await _store()).save_person(pid, await _body(request)))


@router.post("/people/{pid}/{action}")
async def person_action(pid: str, action: str, request: Request):
    s, b = await _store(), await _body(request)
    text = lambda k: str(b.get(k) or "")   # noqa: E731
    work = {"replied": lambda: s.replied(pid, text("note")), "bounced": lambda: s.bounced(pid),
            "oppose": lambda: s.oppose(pid, text("note")), "note": lambda: s.add_note(pid, text("note")),
            "forget": lambda: s.forget(pid),
            "plan": lambda: s.plan_action(pid, text("kind"), text("on"), text("title"))}.get(action)
    if work is None:
        return JSONResponse({"error": "Action inconnue."}, status_code=404)
    return await _do(work())


async def _reviews() -> rev.Reviews:
    from sellbird import dashboard
    return await rev.Reviews(str(dashboard.DB_PATH)).ready()


@router.get("/reviews")
async def reviews():
    return await (await _reviews()).reviews()


@router.post("/reviews")
async def add_review(request: Request):
    return await _do((await _reviews()).save_review("", await _body(request)))


@router.post("/reviews/{rid}")
async def save_review(rid: str, request: Request):
    return await _do((await _reviews()).save_review(rid, await _body(request)))


@router.post("/reviews/{rid}/{action}")
async def review_action(rid: str, action: str):
    return await _do((await _reviews()).review_action(rid, action))


@router.get("/notice")
async def notice():
    return await (await _reviews()).notice()


@router.get("/push")
async def push_key():
    from sellbird import dashboard
    return {"key": rev.public_key(rev.key_file(dashboard.DB_PATH))}


@router.post("/push/{action}")
async def push(action: str, request: Request):
    from sellbird import dashboard
    s, endpoint = await _reviews(), str((await _body(request)).get("endpoint") or "")
    if action == "on":
        return await _do(s.subscribe(endpoint))
    if action == "off":
        return await _do(s.unsubscribe(endpoint))
    return {"sent": await s.notify(rev.key_file(dashboard.DB_PATH))}


@router.post("/tasks/{tid}/{action}")
async def task_action(tid: str, action: str, request: Request):
    s, b = await _store(), await _body(request)
    text = lambda k: str(b.get(k) or "")   # noqa: E731

    async def sent():
        # La confirmation explicite d'Elias est obligatoire.
        if b.get("confirmed") is not True:
            raise Refused("Confirme d'abord que tu as envoyé ce message.")
        return {"log": await s.email_sent(tid)}

    async def regenerate():
        from dbvision.rewrite import rewrite
        from sellbird.dashboard import _offer_brain
        t = await s.task(tid)
        if t["kind"] != "email" or t["status"] != "open":
            raise Refused("Cette action est déjà traitée.")
        cfg = await s.config()
        card = await s.card(t, await s.person(t["prospect_id"]), cfg, await s.texts())
        brain, _, _ = await _offer_brain()
        new = await rewrite(brain, card, cfg["website"])
        await s.edit_email(tid, new["subject"], new["body"])
        return new

    work = {"sent": sent, "regenerate": regenerate, "edit": lambda: s.edit_email(tid, text("subject"), text("body")),
            "approve": lambda: s.approve(tid), "unapprove": lambda: s.unapprove(tid),
            "postpone": lambda: s.postpone(tid, text("on")), "skip": lambda: s.skip(tid), "done": lambda: s.finish_todo(tid),
            "call": lambda: s.call_done(tid, text("result"), text("note"), text("on"), text("at"), text("email"))}.get(action)
    if work is None:
        return JSONResponse({"error": "Action inconnue."}, status_code=404)
    return await _do(work())


@router.post("/undo/{lid}")
async def undo(lid: str):
    return await _do((await _store()).undo_email(lid))


@router.get("/opps")
async def opps():
    return await (await _store()).opps()


@router.post("/opps")
async def add_opp(request: Request):
    return await _do((await _store()).save_opp("", await _body(request)))


@router.post("/opps/{oid}")
async def edit_opp(oid: str, request: Request):
    return await _do((await _store()).save_opp(oid, await _body(request)))


@router.get("/events")
async def events():
    return await (await _store()).events()


@router.post("/events")
async def add_event(request: Request):
    return await _do((await _store()).save_event("", await _body(request)))


@router.post("/events/{eid}")
async def edit_event(eid: str, request: Request):
    return await _do((await _store()).save_event(eid, await _body(request)))


@router.post("/events/{eid}/{action}")
async def event_link(eid: str, action: str, request: Request):
    s, b = await _store(), await _body(request)
    if action == "link":
        return await _do(s.link_event(eid, str(b.get("prospect_id") or ""), str(b.get("role") or ""), str(b.get("source_url") or "")))
    if action == "unlink":
        return await _do(s.unlink_event(eid, str(b.get("company_id") or ""), str(b.get("role") or "")))
    return JSONResponse({"error": "Action inconnue."}, status_code=404)


@router.get("/partners")
async def partners():
    return await (await _store()).partners()


@router.post("/partners")
async def add_partner(request: Request):
    return await _do((await _store()).save_partner("", await _body(request)))


@router.post("/partners/{pid}")
async def edit_partner(pid: str, request: Request):
    return await _do((await _store()).save_partner(pid, await _body(request)))


@router.post("/partners/{pid}/paid")
async def pay_partner(pid: str, request: Request):
    b = await _body(request)
    return await _do((await _store()).pay_partner(pid, b.get("amount"), str(b.get("on") or ""), str(b.get("note") or "")))


@router.get("/report")
async def report():
    return await (await _store()).report()


@router.get("/auto")
async def auto_status():
    from dbvision import auto
    return await auto.status(await _store())


@router.post("/auto/run")
async def auto_run():
    from dbvision import auto
    return await _do(auto.start(await _store()))


@router.get("/stats")
async def stats(start: str, end: str):
    return await _do((await _store()).stats(start, end))


@router.post("/config")
async def save_config(request: Request):
    return await _do((await _store()).save_config(await _body(request)))


@router.get("/texts")
async def texts():
    return await (await _store()).texts()


@router.post("/texts")
async def save_texts(request: Request):
    b = await _body(request)
    return await _do((await _store()).save_text(str(b.get("kind")), str(b.get("key") or ""), b.get("value")))


def cell(value) -> str:
    """Une cellule lue comme du texte : un tableur n'exécute jamais une donnée du web."""
    text = "" if value is None else str(value)
    if text[:1] in "=+-@\t\r" and text and not re.fullmatch(r"[+-]?[\d .,()]+", text):
        return "'" + text
    return text


@router.get("/export/{what}.csv")
async def export(what: str):
    s = await _store()
    if what == "prospects":
        head = ["company", "first_name", "last_name", "title", "email", "email_status", "phone", "website", "location", "country",
                "category", "status", "score", "event", "context", "context_source", "siren", "source_url", "checked_on"]
        rows = [{**p, "score": p["score"]["total"], "phone": p["call_phone"],
                 "category": lib.CATEGORIES.get(p["category"], ("",))[0], "status": STATUSES[p["status"]]} for p in await s.people()]
    elif what == "opportunites":
        head = ["company", "contact", "event", "service", "stage", "estimated", "signed", "invoiced", "collected", "probability",
                "expected_on", "next_action", "next_on", "partner", "commission_pct", "marge_directe", "marge_economique", "taux", "notes"]
        rows = [{**o, "stage": lib.STAGES[o["stage"]], "marge_directe": m["direct"], "marge_economique": m["economic"], "taux": m["economic_pct"]}
                for o in await s.opps() for m in [o["money"]["real"] or o["money"]["planned"]]]
    elif what == "projets":
        head = ["ref", "name", "company", "contact", "service", "etape", "location", "signed_on", "signed", "invoiced", "collected", "left",
                "partner", "marge_prevue", "marge_reelle"]
        names = dict((await s.config())["project_statuses"])
        rows = [{**p, "etape": names.get(p["status"], p["status"]), "marge_prevue": p["money"]["planned"]["economic"],
                 "marge_reelle": p["money"]["real"]["economic"] if p["money"]["real"] else ""} for p in await s.projects()]
    elif what == "taches":
        head = ["title", "detail", "due_on", "priority", "status", "category", "assignee", "created_at", "done_at"]
        rows = await s.rows("SELECT * FROM dbv_todos ORDER BY created_at DESC")
    elif what == "historique":
        head = ["at", "company", "name", "kind", "result", "subject", "note"]
        names = {p["id"]: p for p in await s.people()}
        rows = [{**r, "company": names.get(r["prospect_id"], {}).get("company"), "name": names.get(r["prospect_id"], {}).get("name")}
                for r in await s.rows("SELECT * FROM dbv_log ORDER BY at DESC")]
    else:
        return JSONResponse({"error": "Export inconnu."}, status_code=404)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(head)
    writer.writerows([cell(r.get(k)) for k in head] for r in rows)
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8")
