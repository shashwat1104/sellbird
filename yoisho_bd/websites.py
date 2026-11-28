"""Suggest a website for each organization saved without one.

One web search per organization ("<name> <country> official website"). The
first result that is an organization's own site (not news, a directory, a
job board or social media) becomes a suggestion. It never becomes the
website until you accept it. A suggestion whose domain carries the
organization's name is marked as a name match; "Accept all name matches"
takes only those.
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from yoisho_bd.discovery import classify_source, web_url
from yoisho_bd.store import FOUNDER, DuplicateOrganization, NotFound, Store, name_key, normalize_domain, now_iso

logger = logging.getLogger("yoisho.websites")

_job: dict = {"task": None, "done": 0, "total": 0, "error": ""}


def name_in_domain(name: str, domain: str) -> bool:
    words = [w for w in name_key(name).split() if len(w) >= 3]
    flat = domain.replace(".", "").replace("-", "")
    return bool(words) and words[0] in flat


def pick(org: dict, items: list[dict]) -> dict | None:
    for item in items[:8]:
        url = web_url(item.get("url"))
        domain = normalize_domain(url)
        title = str(item.get("title") or "").strip()
        if not domain or classify_source(domain, title):
            continue
        return {"url": url, "domain": domain, "title": title[:160],
                "name_match": name_in_domain(org["name"], domain)}
    return None


async def missing(store: Store) -> list[dict]:
    async with store.connect() as db:
        async with db.execute(
                "SELECT o.* FROM yo_organizations o WHERE o.archived_at IS NULL AND o.website='' "
                "AND NOT EXISTS (SELECT 1 FROM yo_website_suggestions w WHERE w.org_id=o.id "
                "AND w.status IN ('PENDING','REJECTED','NONE')) ORDER BY o.id") as c:
            return [dict(r) for r in await c.fetchall()]


async def _save(store: Store, org_id: str, found: dict | None) -> None:
    async with store.connect() as db:
        await db.execute(
            "INSERT INTO yo_website_suggestions(org_id, url, domain, title, name_match, status, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (org_id, *(found and (found["url"], found["domain"], found["title"], int(found["name_match"]))
                       or ("", "", "", 0)), "PENDING" if found else "NONE", now_iso()))
        await db.commit()


async def run(store: Store, *, searcher=None, client: httpx.AsyncClient | None = None) -> int:
    from yoisho_bd.discovery import TinyFishSearch
    searcher = searcher or TinyFishSearch()
    todo = await missing(store)
    _job.update(done=0, total=len(todo), error="")
    own = client is None
    client = client or httpx.AsyncClient(timeout=20)
    try:
        for org in todo:
            query = f"{org['name']} {org.get('country') or ''} official website".replace("  ", " ")
            try:
                items = await searcher.search(client, query)
            except Exception as e:          # keep what was found; say why it stopped
                _job["error"] = str(e)
                break
            await _save(store, org["id"], pick(org, items))
            _job["done"] += 1
    finally:
        if own:
            await client.aclose()
    return _job["done"]


def start(store: Store, **kw) -> dict:
    task = _job.get("task")
    if task and not task.done():
        raise ValueError("Already looking for websites.")
    _job["task"] = asyncio.create_task(run(store, **kw))
    return status()


def status() -> dict:
    task = _job.get("task")
    return {"running": bool(task and not task.done()), "done": _job["done"], "total": _job["total"],
            "error": _job["error"]}


async def pending(store: Store) -> list[dict]:
    async with store.connect() as db:
        async with db.execute(
                "SELECT w.*, o.name AS org_name, o.country AS org_country FROM yo_website_suggestions w "
                "JOIN yo_organizations o ON o.id=w.org_id WHERE w.status='PENDING' AND o.website='' "
                "ORDER BY w.name_match DESC, o.name") as c:
            return [dict(r) for r in await c.fetchall()]


async def _set(store: Store, sid: int, status: str) -> None:
    async with store.connect() as db:
        await db.execute("UPDATE yo_website_suggestions SET status=? WHERE id=?", (status, sid))
        await db.commit()


async def accept(store: Store, sid: int, url: str = "") -> dict:
    async with store.connect() as db:
        async with db.execute("SELECT * FROM yo_website_suggestions WHERE id=?", (sid,)) as c:
            row = await c.fetchone()
    if row is None:
        raise NotFound(f"suggestion {sid} not found")
    final = web_url(url) or row["url"]
    try:
        org = await store.update_org(row["org_id"], {"website": final}, actor=FOUNDER,
                                     reason="website from search, accepted")
    except DuplicateOrganization:
        await _set(store, sid, "REJECTED")
        raise
    await _set(store, sid, "ACCEPTED")
    return org


async def reject(store: Store, sid: int) -> None:
    await _set(store, sid, "REJECTED")


async def accept_name_matches(store: Store) -> dict:
    done, skipped = 0, []
    for s in await pending(store):
        if not s["name_match"]:
            continue
        try:
            await accept(store, s["id"])
            done += 1
        except DuplicateOrganization as e:
            skipped.append(f"{s['org_name']}: {e}")
    return {"accepted": done, "skipped": skipped}
