"""People finder: real decision makers at your best organizations, found daily.

Once a day it takes the highest-ranked organizations open for cold email
that have a website and no contacts yet, and for each one:

1. adds the people its research brief names, with the quote and page as source,
   then works out and checks their address (company pattern + verifier);
2. if fewer than 2 people came from the brief, asks Hunter who works there,
   keeps decision-making roles only, verified addresses first;
3. starts quick research for an organization with a verified contact and no
   brief yet, so a draft is possible next time.

Every contact keeps its source. Nothing is emailed: drafting and sending still
wait for your approval. An organization is tried again only after 30 days.
Hunter's monthly search allowance is respected.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta

from yoisho_bd import contacts as cx
from yoisho_bd.store import Store

logger = logging.getLogger("yoisho.peoplefinder")

SETTINGS_KEY = "people_finder"
DEFAULTS = {"enabled": True, "per_day": 3}
MAX_CONTACTS = 2
RETRY_DAYS = 30
LOG_KEEP = 30
SYSTEM = "system"


async def _get(store: Store, key: str, default):
    async with store.connect() as db:
        async with db.execute("SELECT value FROM yo_settings WHERE key=?", (key,)) as c:
            row = await c.fetchone()
    return json.loads(row[0]) if row else default


async def _put(store: Store, key: str, value) -> None:
    async with store.connect() as db:
        await db.execute("INSERT INTO yo_settings(key, value) VALUES(?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))
        await db.commit()


async def get_settings(store: Store) -> dict:
    return {**DEFAULTS, **await _get(store, SETTINGS_KEY, {})}


async def set_settings(store: Store, enabled=None, per_day=None) -> dict:
    s = await get_settings(store)
    if enabled is not None:
        s["enabled"] = bool(enabled)
    if per_day is not None:
        n = int(per_day)
        if not 1 <= n <= 10:
            raise ValueError("per_day: choose 1 to 10 organizations a day")
        s["per_day"] = n
    await _put(store, SETTINGS_KEY, s)
    return s


async def candidates(store: Store, limit: int, *, today: date | None = None) -> list[dict]:
    today = today or date.today()
    tried = await _get(store, "people_finder_tried", {})
    cutoff = (today - timedelta(days=RETRY_DAYS)).isoformat()
    with_contacts = {c["org_id"] for c in await store.list_contacts(include_archived=True, limit=100000)}
    out = []
    for org in await store.list_orgs(sort="rank", descending=True, limit=1000):
        if (not org.get("domain") or org["id"] in with_contacts or tried.get(org["id"], "") > cutoff
                or not Store.cold_outreach_allowed(org)[0]):
            continue
        out.append(org)
        if len(out) >= limit:
            break
    return out


# Who buys Japanese training or placement first: people and learning roles,
# then the top of the company in India, then other heads. Never these functions.
ROLE_ORDER = [
    re.compile(r"\b(hr|human resources?|people|talent|learning|training|l&d|recruit\w*|japan desk|international)\b", re.I),
    re.compile(r"\b(ceo|managing director|md|country (head|manager)|president|founder|director)\b", re.I),
]
SKIP_ROLES = re.compile(r"\b(legal|counsel|finance|accounts?|tax|audit|it|information technology|security|procurement)\b", re.I)


def role_rank(title: str) -> int:
    for i, rx in enumerate(ROLE_ORDER):
        if rx.search(title or ""):
            return i
    return len(ROLE_ORDER)


def _rank(person: dict) -> tuple:
    order = {"VERIFIED": 0, "RISKY": 1, "GUESS": 2}
    return (role_rank(person.get("title", "")), order.get(person.get("verification"), 3),
            -(person.get("hunter_confidence") or 0))


async def run_one(store: Store, org: dict, *, env=None, state=None, hunter=None, finder=None,
                  researcher=None) -> dict:
    """Find up to 2 people for one organization. Returns what happened."""
    hunter = hunter or cx.hunter_people
    out = {"org_id": org["id"], "org": org["name"], "added": 0, "verified": 0, "notes": []}
    names = {c["name"].strip().lower() for c in await store.list_contacts(org_id=org["id"], include_archived=True)}

    async def added(contact):
        out["added"] += 1
        names.add(contact["name"].strip().lower())
        if contact.get("verification_status") == "VERIFIED":
            out["verified"] += 1

    brief = await store.latest_brief(org["id"], done_only=True)
    people = ((((brief or {}).get("content") or {}).get("questions") or {}).get("decision_maker") or {}).get("people") or []
    for i, _ in enumerate(people[:MAX_CONTACTS]):
        try:
            c = await cx.from_brief(store, org["id"], i, actor=SYSTEM)
        except ValueError as e:
            out["notes"].append(str(e))
            continue
        try:
            c = (await cx.find_email(store, c["id"], finder=finder, env=env, state=state, actor=SYSTEM))["contact"]
        except ValueError as e:
            out["notes"].append(f"{c['name']}: {e}")
        await added(c)

    if out["added"] < MAX_CONTACTS:
        try:
            found = await hunter(org, env=env, state=state)
            for p in sorted(found["people"], key=_rank):
                if out["added"] >= MAX_CONTACTS:
                    break
                if (p["name"].strip().lower() in names or p.get("verification") == "INVALID"
                        or SKIP_ROLES.search(p.get("title", ""))):
                    continue
                await added(await cx.add_from_hunter(store, org["id"], p, actor=SYSTEM))
            if not found["people"]:
                out["notes"].append(f"Hunter listed {found['listed']} people, none in a decision-making role")
        except ValueError as e:
            out["notes"].append(f"Hunter: {e}")

    if out["verified"] and not brief:
        try:
            from yoisho_bd import research
            await (researcher or research.start)(store, org["id"], "L1")
            out["notes"].append("quick research started")
        except ValueError as e:
            out["notes"].append(f"research: {e}")
    return out


async def _claim(store: Store, minutes: int = 30) -> bool:
    """One run at a time across the dashboard and the engine."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    stale = (now - timedelta(minutes=minutes)).isoformat()
    async with store.connect() as db:
        cur = await db.execute(
            "INSERT INTO yo_settings(key, value) VALUES('people_finder_running', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value WHERE json_extract(yo_settings.value, '$') < ?",
            (json.dumps(now.isoformat()), stale))
        await db.commit()
        return cur.rowcount == 1


async def _release(store: Store) -> None:
    async with store.connect() as db:
        await db.execute("DELETE FROM yo_settings WHERE key='people_finder_running'")
        await db.commit()


async def run(store: Store, **kw) -> dict:
    if not await _claim(store):
        raise ValueError("The people finder is already running.")
    try:
        return await _run(store, **kw)
    finally:
        await _release(store)


async def _run(store: Store, *, limit: int | None = None, env=None, state=None, today: date | None = None,
               auto: bool = False, **kw) -> dict:
    today = today or date.today()
    settings = await get_settings(store)
    orgs = await candidates(store, limit or settings["per_day"], today=today)
    tried = await _get(store, "people_finder_tried", {})
    results = []
    for org in orgs:
        try:
            results.append(await run_one(store, org, env=env, state=state, **kw))
        except Exception as e:  # one organization never stops the rest
            logger.warning("People finder: %s failed: %s", org["id"], e)
            results.append({"org_id": org["id"], "org": org["name"], "added": 0, "verified": 0, "notes": [str(e)[:200]]})
        tried[org["id"]] = today.isoformat()
    await _put(store, "people_finder_tried", tried)
    entry = {"date": today.isoformat(), "auto": auto, "orgs": len(results), "added": sum(r["added"] for r in results),
             "verified": sum(r["verified"] for r in results), "results": results}
    log = (await _get(store, "people_finder_log", []))[-(LOG_KEEP - 1):] + [entry]
    await _put(store, "people_finder_log", log)
    return entry


async def status(store: Store, state=None) -> dict:
    left = None
    if state is not None:
        from sellbird.integrations import email_finder as ef
        left = await ef.hunter_searches_remaining(state)
    log = await _get(store, "people_finder_log", [])
    return {"settings": await get_settings(store), "hunter_left": left, "log": list(reversed(log))[:10]}


async def tick(store: Store, state, *, today: date | None = None, **kw) -> dict | None:
    """Once a day, when switched on."""
    today = today or date.today()
    settings = await get_settings(store)
    log = await _get(store, "people_finder_log", [])
    if not settings["enabled"] or any(e["date"] == today.isoformat() and e.get("auto") for e in log[-5:]):
        return None
    try:
        out = await run(store, state=state, today=today, auto=True, **kw)
    except ValueError:  # a run already going
        return None
    return out


async def tick_step(ctx) -> None:
    from yoisho_bd import api
    done = await tick(await api.store(), ctx.state)
    if done:
        logger.info("People finder: %s organizations, %s people added, %s verified",
                    done["orgs"], done["added"], done["verified"])
