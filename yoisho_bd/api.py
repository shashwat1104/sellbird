"""JSON endpoints behind the dashboard's sign-in (``/api/yoisho/...``).

Sellbird's guard checks every request here: the dashboard token as a bearer
header, same-origin only, JSON bodies for writes. Errors come back as
``{"error": "..."}`` with 400 (bad input), 403 (not allowed), 404 (missing)
or 409 (duplicate, with the existing record).
"""

from __future__ import annotations

from functools import wraps

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from yoisho_bd import vocab
from yoisho_bd.store import DuplicateOrganization, NotFound, Store

router = APIRouter(prefix="/api/yoisho")

_STORE: Store | None = None


async def store() -> Store:
    global _STORE
    if _STORE is None:
        s = Store.for_sellbird()
        await s.init()
        _STORE = s
    return _STORE


def use_store(s: Store) -> None:
    """Tests point the API at their own database."""
    global _STORE
    _STORE = s


def handled(fn):
    @wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except DuplicateOrganization as e:
            return JSONResponse({"error": str(e), "existing": e.existing}, status_code=409)
        except NotFound as e:
            return JSONResponse({"error": str(e)}, status_code=404)
        except PermissionError as e:
            return JSONResponse({"error": str(e)}, status_code=403)
        except (ValueError, TypeError) as e:
            return JSONResponse({"error": str(e)}, status_code=400)
    return wrapper


async def body(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception as e:
        raise ValueError("send a JSON object") from e
    if not isinstance(data, dict):
        raise ValueError("send a JSON object")
    data.pop("actor", None)        # the change log records who acted, never the request
    return data


def _flag(value) -> bool:
    return str(value).lower() in ("1", "true", "yes")


# ── reference lists for forms ──

@router.get("/vocab")
async def get_vocab():
    return {
        "japan_connection": vocab.JAPAN_CONNECTION, "fit": vocab.FIT,
        "competitor_class": vocab.COMPETITOR_CLASS,
        "relationship_status": vocab.RELATIONSHIP_STATUS, "priority": vocab.PRIORITY,
        "crm_stage": vocab.CRM_STAGE, "research_status": vocab.RESEARCH_STATUS,
        "org_types": vocab.ORG_TYPES, "pillar": vocab.PILLAR, "opp_stage": vocab.OPP_STAGE,
        "task_status": vocab.TASK_STATUS, "task_priority": vocab.TASK_PRIORITY,
        "interaction_kind": vocab.INTERACTION_KIND, "verification": vocab.VERIFICATION,
        "evidence_label": vocab.EVIDENCE_LABEL,
    }


@router.get("/counts")
@handled
async def get_counts():
    return await (await store()).counts()


@router.get("/search")
@handled
async def get_search(q: str = ""):
    return await (await store()).search(q)


# ── organizations ──

@router.get("/orgs")
@handled
async def list_orgs(request: Request):
    params = dict(request.query_params)
    s = await store()
    filters = {k: v for k, v in params.items() if k in Store.ORG_FILTERS and v}
    return {"items": await s.list_orgs(
        search=params.get("search", ""), include_archived=_flag(params.get("archived", "")),
        sort=params.get("sort", "updated"), descending=params.get("dir", "desc") != "asc",
        **filters)}


@router.post("/orgs")
@handled
async def create_org(request: Request):
    data = await body(request)
    name = data.pop("name", "")
    website = data.pop("website", "")
    data = {k: v for k, v in data.items() if v not in (None, "")}
    return await (await store()).create_org(name, website, **data)


@router.get("/orgs/{org_id}")
@handled
async def get_org(org_id: str):
    from yoisho_bd import outreach, research
    s = await store()
    org = await s.get_org(org_id)
    await research.reap(s)
    await outreach.reap(s)
    done = await s.latest_brief(org_id, done_only=True)
    allowed, why = Store.cold_outreach_allowed(org)
    contacts = await s.list_contacts(org_id=org_id, include_archived=True)
    return {
        "org": org,
        "cold_outreach": {"allowed": allowed, "reason": why},
        "contacts": contacts,
        "draftable": {c["id"]: not outreach.blockers(org, c, done, 1) for c in contacts},
        "opportunities": await s.list_opportunities(org_id=org_id, include_archived=True),
        "tasks": await s.list_tasks(status="", org_id=org_id),
        "interactions": await s.list_interactions(org_id=org_id),
        "evidence": await s.list_evidence(org_id),
        "brief": await s.latest_brief(org_id),
        "done_brief": done,
        "briefs": await s.list_briefs(org_id),
        "score": await s.latest_score(org_id),
        "suggestions": research.suggestions(org, done["content"]) if done else [],
        "history": (await s.history(org_id))[-30:],
        "drafts": await s.list_drafts(org_id=org_id),
        "outreach": await _outreach_status(s, org_id),
    }


async def _outreach_status(s, org_id: str) -> dict:
    """contact id -> outreach status (Draft, Sent, Follow-up due, Replied, ...)."""
    from yoisho_bd import followups
    drafts = await s.list_drafts(org_id=org_id)
    out = {}
    for cid in {d["contact_id"] for d in drafts}:
        mine = [d for d in drafts if d["contact_id"] == cid]
        stopped = ""
        try:
            stopped = await followups.stop_reason(await sellbird_state(), await s.get_contact(cid))
        except Exception:
            stopped = ""
        out[cid] = followups.status_for(mine, stopped)
    return out


@router.patch("/orgs/{org_id}")
@handled
async def update_org(org_id: str, request: Request):
    data = await body(request)
    reason = data.pop("_reason", "")
    return await (await store()).update_org(org_id, data, reason=reason)


@router.post("/orgs/{org_id}/competitor")
@handled
async def set_competitor(org_id: str, request: Request):
    data = await body(request)
    return await (await store()).set_competitor_class(
        org_id, data.get("value", ""), reason=data.get("reason", ""))


@router.post("/orgs/{org_id}/relationship")
@handled
async def set_relationship(org_id: str, request: Request):
    data = await body(request)
    return await (await store()).set_relationship_status(
        org_id, data.get("value", ""), note=data.get("note", ""))


@router.post("/orgs/{org_id}/archive")
@handled
async def archive_org(org_id: str, request: Request):
    data = await body(request)
    return await (await store()).archive_org(org_id, reason=data.get("reason", ""))


@router.post("/orgs/{org_id}/restore")
@handled
async def restore_org(org_id: str):
    return await (await store()).restore_org(org_id)


# ── contacts ──

@router.get("/contacts")
@handled
async def list_contacts(search: str = "", org_id: str = "", archived: str = ""):
    return {"items": await (await store()).list_contacts(
        search=search, org_id=org_id, include_archived=_flag(archived))}


@router.post("/contacts")
@handled
async def create_contact(request: Request):
    data = await body(request)
    org_id, name = data.pop("org_id", ""), data.pop("name", "")
    data = {k: v for k, v in data.items() if v not in (None, "")}
    return await (await store()).create_contact(org_id, name, **data)


@router.patch("/contacts/{contact_id}")
@handled
async def update_contact(contact_id: str, request: Request):
    data = await body(request)
    reason = data.pop("_reason", "")
    return await (await store()).update_contact(contact_id, data, reason=reason)


@router.post("/contacts/{contact_id}/archive")
@handled
async def archive_contact(contact_id: str, request: Request):
    data = await body(request)
    return await (await store()).archive_contact(contact_id, reason=data.get("reason", ""))


@router.post("/contacts/{contact_id}/restore")
@handled
async def restore_contact(contact_id: str):
    return await (await store()).restore_contact(contact_id)


# ── opportunities ──

@router.get("/opportunities")
@handled
async def list_opps(search: str = "", pillar: str = "", stage: str = "", active: str = "",
                    archived: str = ""):
    return {"items": await (await store()).list_opportunities(
        search=search, pillar=pillar, stage=stage, active_only=_flag(active),
        include_archived=_flag(archived))}


@router.post("/opportunities")
@handled
async def create_opp(request: Request):
    data = await body(request)
    org_id, name, pillar = data.pop("org_id", ""), data.pop("name", ""), data.pop("pillar", "")
    data = {k: v for k, v in data.items() if v not in (None, "")}
    return await (await store()).create_opportunity(org_id, name, pillar, **data)


@router.patch("/opportunities/{opp_id}")
@handled
async def update_opp(opp_id: str, request: Request):
    data = await body(request)
    reason = data.pop("_reason", "")
    return await (await store()).update_opportunity(opp_id, data, reason=reason)


@router.post("/opportunities/{opp_id}/archive")
@handled
async def archive_opp(opp_id: str, request: Request):
    data = await body(request)
    return await (await store()).archive_opportunity(opp_id, reason=data.get("reason", ""))


@router.post("/opportunities/{opp_id}/restore")
@handled
async def restore_opp(opp_id: str):
    return await (await store()).restore_opportunity(opp_id)


# ── tasks ──

@router.get("/tasks")
@handled
async def list_tasks(search: str = "", status: str = "OPEN"):
    s = await store()
    if status == "OPEN" and not search:
        return {"buckets": await s.task_buckets()}
    return {"items": await s.list_tasks(status=status, search=search)}


@router.post("/tasks")
@handled
async def create_task(request: Request):
    data = await body(request)
    title = data.pop("title", "")
    data = {k: v for k, v in data.items() if v not in (None, "")}
    return await (await store()).create_task(title, **data)


@router.patch("/tasks/{task_id}")
@handled
async def update_task(task_id: str, request: Request):
    data = await body(request)
    reason = data.pop("_reason", "")
    return await (await store()).update_task(task_id, data, reason=reason)


@router.post("/tasks/{task_id}/archive")
@handled
async def archive_task(task_id: str, request: Request):
    data = await body(request)
    return await (await store()).archive_task(task_id, reason=data.get("reason", ""))


# ── interactions and notes ──

@router.post("/interactions")
@handled
async def create_interaction(request: Request):
    data = await body(request)
    kind = data.pop("kind", "")
    data = {k: v for k, v in data.items() if v not in (None, "")}
    return await (await store()).record_interaction(kind, **data)


@router.post("/interactions/{interaction_id}/archive")
@handled
async def archive_interaction(interaction_id: str, request: Request):
    data = await body(request)
    return await (await store()).archive_interaction(interaction_id, reason=data.get("reason", ""))


# ── discovery (Phase 1 step 1d) ──

@router.get("/presets")
async def get_presets():
    from yoisho_bd import presets as p
    return {"presets": [{"key": x.key, "label": x.label, "group": x.group, "pillar": x.pillar,
                         "territory": x.territory, "cities": x.cities(),
                         "sample": x.phrases(limit=3)} for x in p.ordered()]}


@router.post("/discover")
@handled
async def post_discover(request: Request):
    from yoisho_bd import discovery
    data = await body(request)
    cities = data.get("cities") or None
    if cities is not None and not (isinstance(cities, list) and all(isinstance(c, str) for c in cities)):
        raise ValueError("cities: send a list of city names")
    return await discovery.run_preset(await store(), str(data.get("preset", "")), cities=cities,
                                      keywords=str(data.get("keywords", ""))[:120],
                                      limit=int(data.get("limit") or 6))


@router.get("/discover/runs")
@handled
async def get_runs():
    from yoisho_bd import discovery
    return {"runs": await discovery.list_runs(await store())}


@router.get("/discover/runs/{run_id}")
@handled
async def get_run(run_id: str):
    from yoisho_bd import discovery
    return await discovery.get_run(await store(), run_id)


@router.post("/discover/results/{result_id}/save")
@handled
async def save_result(result_id: str, request: Request):
    from yoisho_bd import discovery
    data = await body(request)
    return await discovery.save_result(await store(), result_id, name=str(data.get("name", "")))


@router.post("/discover/results/{result_id}/dismiss")
@handled
async def dismiss_result(result_id: str):
    from yoisho_bd import discovery
    return await discovery.dismiss_result(await store(), result_id)


# ── research briefs (Phase 1 step 1e) ──

@router.post("/orgs/{org_id}/research")
@handled
async def start_research(org_id: str, request: Request):
    from yoisho_bd import research
    data = await body(request)
    return await research.start(await store(), org_id, str(data.get("depth", "L1")).upper())


@router.get("/briefs/{brief_id}")
@handled
async def get_brief(brief_id: str):
    return await (await store()).get_brief(brief_id)


# ── scoring (Phase 1 step 1g) ──

@router.post("/orgs/{org_id}/score")
@handled
async def rescore(org_id: str):
    from yoisho_bd import scoring
    return await scoring.score_org(await store(), org_id)


# ── contacts (Phase 1 step 1h) ──

@router.post("/orgs/{org_id}/contacts/from-brief")
@handled
async def contact_from_brief(org_id: str, request: Request):
    from yoisho_bd import contacts
    data = await body(request)
    return await contacts.from_brief(await store(), org_id, int(data.get("index", -1)))


@router.post("/orgs/{org_id}/hunter-people")
@handled
async def org_hunter_people(org_id: str):
    from yoisho_bd import contacts
    org = await (await store()).get_org(org_id)
    return await contacts.hunter_people(org, state=await contacts.sellbird_state())


@router.post("/orgs/{org_id}/contacts/from-hunter")
@handled
async def contact_from_hunter(org_id: str, request: Request):
    from yoisho_bd import contacts
    return await contacts.add_from_hunter(await store(), org_id, await body(request))


@router.post("/contacts/{contact_id}/find-email")
@handled
async def contact_find_email(contact_id: str):
    from yoisho_bd import contacts
    return await contacts.find_email(await store(), contact_id, state=await contacts.sellbird_state())


# ── Today: next actions and recent changes (Phase 1 step 1i) ──

@router.get("/next-actions")
@handled
async def next_actions():
    from yoisho_bd import nextactions
    s = await store()
    return {"actions": await nextactions.build(s), "recent": await s.recent()}


# ── import your own list ──

@router.post("/import")
@handled
async def import_list(request: Request):
    from yoisho_bd import importer, scoring
    data = await body(request)
    text = data.get("csv")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("csv: send the file's text")
    s = await store()
    result = await importer.import_text(s, text)
    for org_id in result.created:              # sets territory and a first score
        await scoring.score_org(s, org_id)
    return result.as_dict()


# ── website suggestions ──

@router.get("/websites")
@handled
async def get_websites():
    from yoisho_bd import websites
    s = await store()
    return {"status": websites.status(), "pending": await websites.pending(s),
            "missing": len(await websites.missing(s))}


@router.post("/websites/find")
@handled
async def find_websites():
    from yoisho_bd import websites
    return websites.start(await store())


@router.post("/websites/accept-matches")
@handled
async def accept_matching_websites():
    from yoisho_bd import websites
    return await websites.accept_name_matches(await store())


@router.post("/websites/{sid}/accept")
@handled
async def accept_website(sid: int, request: Request):
    from yoisho_bd import websites
    data = await body(request)
    return await websites.accept(await store(), sid, str(data.get("url", "")))


@router.post("/websites/{sid}/reject")
@handled
async def reject_website(sid: int):
    from yoisho_bd import websites
    await websites.reject(await store(), sid)
    return {"ok": True}


# ── outreach drafts and approval (Phase 2 steps 2c and 2d) ──

_STATE = None


async def sellbird_state():
    global _STATE
    if _STATE is None:
        from sellbird.state import StateManager
        st = StateManager()
        await st.init_db()
        _STATE = st
    return _STATE


def use_state(st) -> None:
    """Tests point approval at their own Sellbird database."""
    global _STATE
    _STATE = st


@router.post("/contacts/{contact_id}/drafts")
@handled
async def start_draft(contact_id: str):
    from yoisho_bd import outreach
    return await outreach.start(await store(), contact_id)


@router.get("/drafts")
@handled
async def list_drafts(status: str = "", org_id: str = ""):
    from yoisho_bd import outreach
    s = await store()
    await outreach.reap(s)
    return {"items": await s.list_drafts(status=status.upper(), org_id=org_id)}


@router.get("/drafts/{draft_id}")
@handled
async def get_draft(draft_id: str):
    s = await store()
    draft = await s.get_draft(draft_id)
    evidence = {e["id"]: e for e in await s.list_evidence(draft["org_id"])}
    return {"draft": draft, "contact": await s.get_contact(draft["contact_id"]),
            "org": await s.get_org(draft["org_id"]),
            "evidence": [evidence[i] for i in draft["evidence"] if i in evidence]}


@router.patch("/drafts/{draft_id}")
@handled
async def edit_draft(draft_id: str, request: Request):
    from yoisho_bd import outreach
    data = await body(request)
    return await outreach.edit(await store(), draft_id, str(data.get("subject", "")), str(data.get("body", "")))


@router.post("/drafts/{draft_id}/approve")
@handled
async def approve_draft(draft_id: str):
    from sellbird.config import load_config
    from yoisho_bd import outreach
    provider = load_config().channels.email.provider
    return await outreach.approve(await store(), await sellbird_state(), draft_id, provider=provider)


@router.post("/drafts/{draft_id}/reject")
@handled
async def reject_draft(draft_id: str, request: Request):
    from yoisho_bd import outreach
    data = await body(request)
    return await outreach.reject(await store(), draft_id, str(data.get("reason", "")))



# ── replies: forwarding and inbox (Phase 2 steps 2g and 2h) ──

@router.get("/replies")
@handled
async def list_replies():
    from yoisho_bd import replies
    s = await store()
    items = await replies.list_replies(s)
    return {"items": items, "notify": await replies.get_notify(s),
            "problems": sum(1 for r in items if r["forward_status"] in ("FAILED", "CHECK")),
            "unset": sum(1 for r in items if r["forward_status"] == "NOT_SET")}


@router.get("/replies/{reply_id}")
@handled
async def get_reply(reply_id: str):
    from yoisho_bd import replies
    s = await store()
    r = await replies.get_reply(s, reply_id)
    drafts = [d for d in await s.list_drafts(contact_id=r["contact_id"]) if d.get("reply_id") == reply_id] if r["contact_id"] else []
    return {"reply": r, "contact": await s.get_contact(r["contact_id"]) if r["contact_id"] else None,
            "org": await s.get_org(r["org_id"]) if r["org_id"] else None, "drafts": drafts}


@router.put("/settings/reply-notify")
@handled
async def set_reply_notify(request: Request):
    from yoisho_bd import replies
    data = await body(request)
    return await replies.set_notify(await store(), data.get("to", []), data.get("cc", []))


@router.post("/replies/{reply_id}/forward-again")
@handled
async def forward_again(reply_id: str):
    """For a forward that failed 8 times, or one marked 'check' after you
    looked in Sent Items and found it missing."""
    from yoisho_bd import replies
    s = await store()
    r = await replies.get_reply(s, reply_id)
    if r["forward_status"] not in ("FAILED", "CHECK"):
        raise ValueError("Only a failed forward, or one marked check, goes again.")
    async with s.connect() as db:
        await db.execute("UPDATE yo_replies SET forward_status='PENDING', forward_attempts=0, forward_next_at='' WHERE id=?",
                         (reply_id,))
        await db.commit()
    return await replies.get_reply(s, reply_id)


# ── email health (Phase 2 step 2i) ──

@router.get("/health")
@handled
async def email_health():
    from sellbird.config import load_config
    from yoisho_bd import health
    return await health.summary(await store(), await sellbird_state(), load_config())


@router.post("/health/dns")
@handled
async def email_health_dns():
    from sellbird.config import load_config
    from yoisho_bd import health
    address = load_config().persona.email or ""
    return await health.run_dns(await store(), address.partition("@")[2])


@router.post("/health/pause")
@handled
async def email_health_pause():
    from yoisho_bd import health
    await health.pause(await sellbird_state())
    return {"paused": True}


@router.post("/health/resume")
@handled
async def email_health_resume(request: Request):
    from yoisho_bd import health
    data = await body(request)
    await health.resume(await sellbird_state(), str(data.get("confirm", "")))
    return {"paused": False}


# ── people finder ──

_finder_task = None


@router.get("/people-finder")
@handled
async def people_finder_status():
    from yoisho_bd import peoplefinder
    out = await peoplefinder.status(await store(), await sellbird_state())
    out["running"] = bool(_finder_task and not _finder_task.done())
    return out


@router.put("/people-finder")
@handled
async def people_finder_settings(request: Request):
    from yoisho_bd import peoplefinder
    data = await body(request)
    return await peoplefinder.set_settings(await store(), data.get("enabled"), data.get("per_day"))


@router.post("/people-finder/run")
@handled
async def people_finder_run():
    import asyncio
    from yoisho_bd import peoplefinder
    global _finder_task
    if _finder_task and not _finder_task.done():
        raise ValueError("The people finder is already running.")
    s, st = await store(), await sellbird_state()
    _finder_task = asyncio.create_task(peoplefinder.run(s, state=st))
    return {"running": True}


# ── LinkedIn notes and Risky addresses ──

@router.post("/contacts/{contact_id}/linkedin-note")
@handled
async def contact_linkedin_note(contact_id: str):
    from yoisho_bd import linkedin
    return await linkedin.draft_note(await store(), contact_id)


@router.put("/risky")
@handled
async def risky_settings(request: Request):
    from yoisho_bd import risky
    data = await body(request)
    if data.get("restart") and str(data.get("confirm", "")).strip().lower() != "restart":
        raise ValueError("Type restart to confirm.")
    return await risky.set_policy(await store(), enabled=data.get("enabled"), restart=bool(data.get("restart")))
