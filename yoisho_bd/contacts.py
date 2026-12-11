"""Phase 1 step 1h: contacts, two at most per organization, never without a source.

Three ways in, all started by you:

1. From a research brief: a person the brief names with a checked quote.
   The source is the page that names them.
2. From Hunter: Hunter lists people it holds for the organization's domain
   (one search credit, 25 a month on the free plan). Only decision-making
   roles are shown. You choose who to add.
3. By hand, with where you found the person.

Finding an email uses Sellbird's finder: the address pattern the company
uses (from its own site, or Hunter), then one check with a verifier (Reoon,
ZeroBounce or Hunter). The result is labelled Verified, Risky (catch-all),
Guess or Invalid. A guess is never shown as verified.
"""

from __future__ import annotations

import re

from yoisho_bd import vocab
from yoisho_bd.store import FOUNDER, NotFound, Store

# Roles worth approaching (brief section 8.8), matched on job titles.
DECISION_ROLES = re.compile(
    r"\b(founder|co-?founder|owner|ceo|chief|president|managing director|md|director|head|vp|"
    r"vice president|general manager|gm|partner|principal|dean|chair|hr|human resources|talent|"
    r"recruit\w*|people|admissions?|international|global|business development|bd|"
    r"country manager|plant manager|learning|training|l&d)\b", re.I)

STATUS = {"verified": "VERIFIED", "risky": "RISKY", "guess": "GUESS", "invalid": "INVALID"}


def split_name(name: str) -> tuple[str, str]:
    parts = [p for p in re.split(r"\s+", (name or "").strip()) if p and not p.endswith(".")]
    if len(parts) < 2:
        return (parts[0] if parts else ""), ""
    return parts[0], parts[-1]


async def from_brief(store: Store, org_id: str, index: int, *, actor: str = FOUNDER) -> dict:
    brief = await store.latest_brief(org_id, done_only=True)
    if not brief:
        raise NotFound("no research brief for this organization yet")
    people = ((brief["content"].get("questions") or {}).get("decision_maker") or {}).get("people") or []
    if not 0 <= index < len(people):
        raise NotFound("this person is not in the latest brief")
    p = people[index]
    existing = [c for c in await store.list_contacts(org_id=org_id, include_archived=True)
                if c["name"].strip().lower() == p["name"].strip().lower()]
    if existing:
        raise ValueError(f"{p['name']} is already a contact ({existing[0]['id']})")
    return await store.create_contact(
        org_id, p["name"], actor=actor, job_title=p.get("title", ""), source=p.get("source_url", "") or brief["id"],
        confidence="high", notes=f"Named on the organization's page ({brief['id']}): \"{p.get('quote', '')}\"")


async def hunter_people(org: dict, *, env=None, state=None) -> dict:
    """People Hunter holds for the domain, decision-making roles only.
    Spends one Hunter search credit."""
    from sellbird.integrations import email_finder as ef
    domain = org.get("email_domain") or org.get("domain") or ""
    if not domain:
        raise ValueError("this organization has no website, so Hunter has no domain to search")
    env = env if env is not None else _env()
    key = str(getattr(env, "hunter_api_key", "") or "").strip()
    if not key:
        raise ValueError("HUNTER_API_KEY is empty in .env. Add your free Hunter key first.")
    if state is not None:
        left = await ef.hunter_searches_remaining(state)
        if left <= 0:
            raise ValueError("No Hunter searches left this month.")
        await ef.record_hunter_search(state)
    raw = await ef.hunter_domain_people(domain, key, limit=10)
    if raw is None:
        raise ValueError("Hunter did not answer for this domain. Try again later.")
    people = []
    for e in raw:
        first, last = (e.get("first_name") or "").strip(), (e.get("last_name") or "").strip()
        title = (e.get("position") or "").strip()
        if not (first and last) or not DECISION_ROLES.search(title):
            continue
        verdict = (e.get("verification") or {}).get("status") or ""
        people.append({"name": f"{first} {last}", "title": title, "email": (e.get("value") or "").lower(),
                       "department": e.get("department") or "", "linkedin": e.get("linkedin") or "",
                       "hunter_confidence": e.get("confidence"),
                       "verification": {"valid": "VERIFIED", "accept_all": "RISKY", "invalid": "INVALID"}
                       .get(verdict, "GUESS")})
    return {"domain": domain, "people": people, "listed": len(raw)}


async def add_from_hunter(store: Store, org_id: str, person: dict, *, actor: str = FOUNDER) -> dict:
    name = str(person.get("name", "")).strip()
    email = str(person.get("email", "")).strip().lower()
    status = person.get("verification") if person.get("verification") in vocab.VERIFICATION else "GUESS"
    return await store.create_contact(
        org_id, name, actor=actor, job_title=str(person.get("title", ""))[:120], department=str(person.get("department", ""))[:80],
        email=email, email_source="Hunter domain search" if email else "", verification_status=status if email else "UNVERIFIED",
        linkedin=str(person.get("linkedin", ""))[:200], source="Hunter domain search", confidence="medium")


async def find_email(store: Store, contact_id: str, *, finder=None, env=None, state=None, actor: str = FOUNDER) -> dict:
    """Find and check one email for a contact who has none."""
    contact = await store.get_contact(contact_id)
    if contact.get("email"):
        raise ValueError("this contact already has an email")
    org = await store.get_org(contact["org_id"])
    first, last = split_name(contact["name"])
    if not (first and last):
        raise ValueError("a first and last name are needed to work out an email")
    if not (org.get("email_domain") or org.get("domain")):
        raise ValueError("the organization has no website, so there is no email domain")
    if finder is None:
        from sellbird.integrations.email_finder import find_email as finder
    result = await finder(first, last, org.get("email_domain") or org["domain"], verify=True, env=env if env is not None else _env(),
                          state=state)
    if not result.email or result.status == "invalid":
        await store.update_contact(contact_id, {"verification_status": "INVALID" if result.email else "UNVERIFIED"},
                                   actor=actor, reason="email lookup found no deliverable address")
        return {"contact": await store.get_contact(contact_id), "found": False, "status": result.status}
    contact = await store.update_contact(contact_id, {
        "email": result.email, "verification_status": STATUS.get(result.status, "GUESS"),
        "email_source": f"company address pattern {result.pattern or ''}".strip() + " + verifier check"},
        actor=actor, reason="email lookup")
    return {"contact": contact, "found": True, "status": result.status}


def _env():
    from sellbird.config import load_env
    return load_env()


async def sellbird_state():
    from sellbird.state import StateManager
    state = StateManager()
    await state.init_db()
    return state
