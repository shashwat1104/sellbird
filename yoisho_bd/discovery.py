"""Phase 1 step 1d: discovery runs.

A run takes one preset, builds its search phrases (priority cities first),
searches the web through TinyFish, and sorts every hit:

    NEW        a possible organization, not yet in the CRM
    IN_CRM     already in the CRM as a cold prospect (named, never duplicated)
    KNOWN      already in the CRM with a relationship: partner, client, ...
    R1_LIKELY  looks like a Japanese training institute in India (Rule R1)
    SOURCE     an article, list, directory or social page: useful to open,
               but not an organization

Nothing is saved to the CRM until the founder presses Save. Saving records
the name, website and the search that found it, plus one evidence row with
the source link. City, country and type stay empty: a company found by
searching "Pune" is not proven to be in Pune. Research fills them later.

Every run and every hit is kept, so earlier research is never lost and a
domain seen before is recognised.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx

from yoisho_bd.presets import PRESETS, Preset
from yoisho_bd.store import (FOUNDER, DuplicateOrganization, NotFound, Store, normalize_domain,
                             now_iso)

# Pages that are about organizations rather than being one: news, reference,
# job boards, social, directories common in India and Japan. Sellbird's own
# junk filter (US directories, social, "list of ...") is checked as well.
SOURCE_DOMAINS = tuple(re.compile(p, re.I) for p in (
    r"(^|\.)(wikipedia|wikiwand|britannica|quora|reddit|medium|scribd|slideshare)\.",
    r"(^|\.)(economictimes|livemint|business-standard|thehindu|thehindubusinessline|"
    r"hindustantimes|indiatimes|financialexpress|moneycontrol|ndtv|indianexpress|"
    r"nikkei|japantimes|asahi|mainichi|yomiuri|reuters|bloomberg|forbes)\.",
    r"(^|\.)(justdial|sulekha|indiamart|tradeindia|zaubacorp|tofler|crunchbase|zoominfo|"
    r"ambitionbox|naukri|shine|monsterindia|internshala|apna|foundit)\.",
    r"(^|\.)(shiksha|collegedunia|careers360|leverageedu|yocket|gaijinpot|daijob|"
    r"careercross|japan-dev|tokyodev|jobsinjapan)\.",
    r"(^|\.)(gov\.in|nic\.in|go\.jp|jetro\.go\.jp|mofa\.go\.jp|studyinjapan\.go\.jp)$",
    r"(^|\.)(youtube|facebook|instagram|linkedin|x|twitter)\.",
))
SOURCE_TITLES = re.compile(
    r"\b(list of|top \d+|\d+ best|best \d+|ranking|news|article|blog|guide to|how to)\b", re.I)

JP_TEACHING = re.compile(
    r"\b(japanese (language )?(classes|course|courses|institute|academy|coaching|training|"
    r"tuition|school|teacher)|learn japanese|jlpt (coaching|classes|course|preparation|prep)|"
    r"nihongo)\b", re.I)
INDIA_HINT = re.compile(
    r"\b(india|delhi|gurugram|gurgaon|noida|mumbai|pune|bengaluru|bangalore|chennai|"
    r"hyderabad|ahmedabad|kolkata|chandigarh|punjab|jaipur|lucknow|kochi)\b", re.I)
NOT_INSTITUTE = re.compile(r"\b(university|college|embassy|consulate|japan foundation)\b", re.I)


@dataclass
class Hit:
    title: str
    url: str
    domain: str
    snippet: str
    rank: int
    phrase: str
    city: str


class TinyFishSearch:
    """Web search through Sellbird's TinyFish provider (its pacing and limits),
    keeping each result's summary text, which Sellbird's own mapping drops."""

    def __init__(self, env: dict | None = None):
        from sellbird.collectors.discover import TinyFish
        from sellbird.config import load_env
        self.env = env if env is not None else load_env().model_dump()
        self.provider = TinyFish()

    async def search(self, client: httpx.AsyncClient, phrase: str) -> list[dict]:
        key = str(self.env.get("tinyfish_api_key", "")).strip()
        if not key:
            raise RuntimeError("TINYFISH_API_KEY is empty in .env")
        await self.provider._pace()
        r = await client.get(self.provider.ENDPOINT, params={"query": phrase, "page": 0},
                             headers={"X-API-Key": key, "Accept": "application/json"})
        if r.status_code == 401:
            raise RuntimeError("TinyFish refused the key (HTTP 401). Check TINYFISH_API_KEY.")
        if r.status_code == 429:
            raise RuntimeError("TinyFish rate limit reached (30 a minute, 500 an hour). Try again later.")
        r.raise_for_status()
        data = r.json()
        items = data.get("results") if isinstance(data, dict) else None
        return [i for i in (items or []) if isinstance(i, dict)]


def _snippet(item: dict) -> str:
    for key in ("snippet", "description", "content", "summary", "text"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return re.sub(r"\s+", " ", value).strip()[:500]
    return ""


def classify_source(domain: str, title: str) -> str:
    """Why this hit is a source page rather than an organization, or ''."""
    from sellbird.collectors.discover import is_junk
    if any(p.search(domain) for p in SOURCE_DOMAINS):
        return "News, directory, job board or social page"
    if is_junk(domain, title):
        return "Directory, list or social page"
    if SOURCE_TITLES.search(title or ""):
        return "Article or list: open it for organizations it names"
    return ""


def looks_r1(preset: Preset, domain: str, title: str, snippet: str) -> str:
    """Evidence text when the hit reads as a Japanese training institute in
    India (Rule R1), else ''. Universities, embassies and the Japan
    Foundation are never R1, nor is a school in Japan."""
    text = f"{title} {snippet}"
    if not JP_TEACHING.search(text) or NOT_INSTITUTE.search(text):
        return ""
    in_india = domain.endswith(".in") or bool(INDIA_HINT.search(text)) or preset.territory == "india"
    in_japan = domain.endswith(".jp") and not INDIA_HINT.search(text)
    if in_india and not in_japan:
        return (title or domain)[:160]
    return ""


def _org_name(title: str, domain: str) -> str:
    from sellbird.collectors.discover import business_name
    return business_name(title, domain) or domain


async def run_preset(store: Store, preset_key: str, *, cities: list[str] | None = None,
                     keywords: str = "", limit: int = 6, searcher=None,
                     client: httpx.AsyncClient | None = None) -> dict:
    preset = PRESETS.get(preset_key)
    if preset is None:
        raise ValueError(f"preset: unknown preset {preset_key!r}")
    limit = max(1, min(int(limit or 6), 20))
    phrases = preset.phrases(cities, keywords, limit)
    searcher = searcher or TinyFishSearch()

    async with store.connect() as db:
        run_id = await store._next_id(db, "yo_discovery_runs")
        await db.execute(
            "INSERT INTO yo_discovery_runs(id, preset, cities, keywords, phrases, started_at) "
            "VALUES (?,?,?,?,?,?)",
            (run_id, preset.key, json.dumps(cities or []), keywords, json.dumps(phrases), now_iso()))
        await db.commit()

    seen: set[str] = set()
    found = new = searches = 0
    error = ""
    own_client = client is None
    client = client or httpx.AsyncClient(timeout=20)
    try:
        for phrase in phrases:
            city = next((c for c in (cities or preset.cities()) if c and c.lower() in phrase.lower()), "")
            try:
                items = await searcher.search(client, phrase)
            except Exception as e:  # keep what was found, say what failed
                error = str(e)
                break
            searches += 1
            for rank, item in enumerate(items, start=1):
                url = item.get("url") if isinstance(item.get("url"), str) else ""
                domain = normalize_domain(url)
                if not domain or domain in seen:
                    continue
                seen.add(domain)
                title = str(item.get("title") or item.get("site_name") or "").strip()
                hit = Hit(title, url, domain, _snippet(item), rank, phrase, city)
                status, note, org_id = await _sort(store, preset, hit)
                found += 1
                new += status in ("NEW", "R1_LIKELY")
                async with store.connect() as db:
                    rid = await store._next_id(db, "yo_discovery_results")
                    await db.execute(
                        "INSERT INTO yo_discovery_results(id, run_id, name, title, snippet, url, domain, "
                        "phrase, city, rank, status, status_note, org_id, created_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (rid, run_id, _org_name(hit.title, domain), hit.title, hit.snippet, url, domain,
                         phrase, city, rank, status, note, org_id, now_iso()))
                    await db.commit()
    finally:
        if own_client:
            await client.aclose()
        async with store.connect() as db:
            await db.execute(
                "UPDATE yo_discovery_runs SET searches=?, found=?, new_count=?, status=?, error=?, "
                "finished_at=? WHERE id=?",
                (searches, found, new, "FAILED" if error and not searches else
                 ("PARTIAL" if error else "DONE"), error, now_iso(), run_id))
            await db.commit()
    return await get_run(store, run_id)


async def _sort(store: Store, preset: Preset, hit: Hit) -> tuple[str, str, str]:
    reason = classify_source(hit.domain, hit.title)
    if reason:
        return "SOURCE", reason, ""
    name = _org_name(hit.title, hit.domain)
    dup = await store.find_duplicate(name, hit.url)
    if dup:
        org, why = dup
        if org["relationship_status"] != "COLD_PROSPECT":
            from yoisho_bd import vocab
            label = vocab.RELATIONSHIP_STATUS.get(org["relationship_status"], "")
            return "KNOWN", f"{label}: {org['name']} ({org['id']})", org["id"]
        if org["competitor_class"] == "RED":
            return "KNOWN", f"Red: {org['name']} ({org['id']})", org["id"]
        return "IN_CRM", f"Already in your CRM as {org['id']} ({why})", org["id"]
    evidence = looks_r1(preset, hit.domain, hit.title, hit.snippet)
    if evidence:
        return "R1_LIKELY", "Looks like a Japanese training institute in India (Rule R1)", ""
    return "NEW", "", ""


async def get_run(store: Store, run_id: str) -> dict:
    async with store.connect() as db:
        async with db.execute("SELECT * FROM yo_discovery_runs WHERE id=?", (run_id,)) as c:
            run = await c.fetchone()
        if run is None:
            raise NotFound(f"{run_id} not found")
        async with db.execute(
                "SELECT * FROM yo_discovery_results WHERE run_id=? ORDER BY "
                "CASE status WHEN 'NEW' THEN 0 WHEN 'R1_LIKELY' THEN 1 WHEN 'IN_CRM' THEN 2 "
                "WHEN 'KNOWN' THEN 3 ELSE 4 END, rank, id", (run_id,)) as c:
            results = [dict(r) for r in await c.fetchall()]
    run = dict(run)
    run["phrases"] = json.loads(run["phrases"] or "[]")
    run["cities"] = json.loads(run["cities"] or "[]")
    run["preset_label"] = PRESETS[run["preset"]].label if run["preset"] in PRESETS else run["preset"]
    run["results"] = results
    return run


async def list_runs(store: Store, limit: int = 20) -> list[dict]:
    async with store.connect() as db:
        async with db.execute("SELECT * FROM yo_discovery_runs ORDER BY started_at DESC, id DESC LIMIT ?",
                              (int(limit),)) as c:
            runs = [dict(r) for r in await c.fetchall()]
    for run in runs:
        run["preset_label"] = PRESETS[run["preset"]].label if run["preset"] in PRESETS else run["preset"]
        run["phrases"] = json.loads(run["phrases"] or "[]")
    return runs


async def _result(store: Store, result_id: str) -> dict:
    async with store.connect() as db:
        async with db.execute("SELECT * FROM yo_discovery_results WHERE id=?", (result_id,)) as c:
            row = await c.fetchone()
    if row is None:
        raise NotFound(f"{result_id} not found")
    return dict(row)


async def _mark(store: Store, result_id: str, decided: str, org_id: str = "") -> None:
    async with store.connect() as db:
        await db.execute("UPDATE yo_discovery_results SET decided=?, org_id=COALESCE(NULLIF(?, ''), org_id) "
                         "WHERE id=?", (decided, org_id, result_id))
        await db.commit()


async def save_result(store: Store, result_id: str, *, name: str = "") -> dict:
    """Add a hit to the CRM as an organization. Returns the organization."""
    hit = await _result(store, result_id)
    if hit["status"] in ("IN_CRM", "KNOWN"):
        raise ValueError(f"already in your CRM as {hit['org_id']}")
    if hit["status"] == "SOURCE":
        raise ValueError("this is an article or directory page, not an organization")
    if hit["decided"] == "SAVED":
        raise ValueError(f"already saved as {hit['org_id']}")
    preset = PRESETS.get((await get_run(store, hit["run_id"]))["preset"])
    label = preset.label if preset else "a discovery search"
    try:
        org = await store.create_org(
            (name or hit["name"]).strip(), hit["url"], actor=FOUNDER,
            sources=hit["url"],
            notes=f"Found by the preset \"{label}\", searching: {hit['phrase']}")
    except DuplicateOrganization as dup:
        await _mark(store, result_id, "DUPLICATE", dup.existing["id"])
        raise
    claim = f"Web search result for \"{hit['phrase']}\": {hit['title'] or hit['domain']}"
    if hit["snippet"]:
        claim += f". Summary: {hit['snippet']}"
    await store.add_evidence(org["id"], "discovery", claim, "INFERENCE", source_url=hit["url"],
                             source_title=hit["title"], confidence="low")
    if hit["status"] == "R1_LIKELY":
        org = await store.set_competitor_class(
            org["id"], "RED", actor="rule:R1",
            reason=f"Rule R1: Japanese training institute in India. Evidence: {hit['title'] or hit['domain']} ({hit['url']})")
    await _mark(store, result_id, "SAVED", org["id"])
    return org


async def dismiss_result(store: Store, result_id: str) -> dict:
    await _result(store, result_id)
    await _mark(store, result_id, "DISMISSED")
    return await _result(store, result_id)


async def seen_before(store: Store, domain: str) -> int:
    """How many earlier hits had this domain."""
    async with store.connect() as db:
        async with db.execute("SELECT COUNT(*) FROM yo_discovery_results WHERE domain=?",
                              (normalize_domain(domain),)) as c:
            (n,) = await c.fetchone()
    return n
