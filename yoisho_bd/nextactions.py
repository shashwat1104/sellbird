"""Phase 1 step 1i: your top next actions, worked out from the database.

Each action says what to do, why, its priority, the expected outcome, the
time it takes, and which record to open. Rules, in order of urgency:

    task        an open task due today or overdue
    follow-up   an organization or opportunity whose next action date has come
    research    a saved organization not researched yet
    deepen      a P1 or P2 with only quick research: run full research
    contact     a P1 or P2 with no contact: find the decision-maker
    email       a contact at a P1 or P2 with no email: find and check it
    meet        a Delhi NCR P1 or P2 with a contact: suggest meeting in person
    qualify     an opportunity still at Identified with no next action

Red organizations get no cold-outreach actions, and existing partners,
clients and suppressed organizations get none of the prospecting ones
(tasks and follow-ups you set still show). Within the same urgency, a
higher score ranks first, and territory breaks near-ties.
"""

from __future__ import annotations

from datetime import date

from yoisho_bd.presets import tier_of
from yoisho_bd.store import Store, today

URGENCY = {"task": 90, "follow-up": 80, "research": 60, "deepen": 50, "contact": 55,
           "email": 45, "meet": 40, "qualify": 35}
TIER_BONUS = {1: 5, 2: 4, 3: 3, 4: 2, 5: 1}
PRIORITY_WORD = {"P1": "High", "P2": "High", "P3": "Medium", "MONITOR": "Low", "": "Medium"}


def _prospecting_ok(org: dict) -> bool:
    return (not org.get("archived_at") and org.get("competitor_class") != "RED"
            and org.get("relationship_status") in ("COLD_PROSPECT", "PREVIOUSLY_CONTACTED", None, ""))


def _rank(kind: str, org: dict | None, extra: int = 0) -> int:
    score = (org or {}).get("opportunity_score") or 0
    tier = TIER_BONUS.get((org or {}).get("territory_tier") or 0, 0)
    return URGENCY[kind] * 1000 + score * 10 + tier * 10 + extra


def _action(kind, title, why, priority, outcome, minutes, target, org=None, extra=0):
    return {"kind": kind, "title": title, "why": why, "priority": priority, "outcome": outcome,
            "minutes": minutes, "target": target, "org_id": (org or {}).get("id", ""),
            "org_name": (org or {}).get("name", ""), "rank": _rank(kind, org, extra)}


async def build(store: Store, *, on: date | None = None, limit: int = 5) -> list[dict]:
    on = on or today()
    day = on.isoformat()
    orgs = {o["id"]: o for o in await store.list_orgs(limit=100000)}
    contacts = await store.list_contacts(limit=100000)
    opps = await store.list_opportunities(limit=100000)
    by_org_contacts: dict[str, list] = {}
    for c in contacts:
        by_org_contacts.setdefault(c["org_id"], []).append(c)
    actions: list[dict] = []

    # tasks due
    buckets = await store.task_buckets(on=on)
    for t in buckets["overdue"] + buckets["today"]:
        org = orgs.get(t.get("org_id") or "")
        late = t["due_date"] < day
        actions.append(_action(
            "task", t["title"], f"{'Overdue since' if late else 'Due'} {t['due_date']}.",
            {"HIGH": "High", "MEDIUM": "Medium", "LOW": "Low"}.get(t.get("priority"), "Medium"),
            "Task done and logged.", 15, {"tab": "ytasks"} if not org else {"org": org["id"]}, org,
            extra=(1 if late else 0) * 5 + {"HIGH": 3, "MEDIUM": 2, "LOW": 1}.get(t.get("priority"), 2)))

    for org in orgs.values():
        cs = [c for c in by_org_contacts.get(org["id"], []) if not c.get("archived_at")]
        prio = org.get("priority") or ""
        word = PRIORITY_WORD.get(prio, "Medium")
        label = prio if prio and prio != "MONITOR" else ("Monitor" if prio else "not scored")
        # follow-ups you set
        if org.get("next_action") and org.get("next_action_date") and org["next_action_date"] <= day:
            actions.append(_action("follow-up", org["next_action"], f"Next action date {org['next_action_date']} has come.",
                                   word, "Next step taken, and a new date set.", 15, {"org": org["id"]}, org))
        if not _prospecting_ok(org):
            continue
        status = org.get("research_status") or "NOT_STARTED"
        if status in ("NOT_STARTED", "FAILED"):
            actions.append(_action("research", f"Research {org['name']}",
                                   "Saved but not researched yet." if status == "NOT_STARTED" else "The last research run failed.",
                                   "Medium", "Japan connection, fit, opportunities and a score.", 2, {"org": org["id"]}, org))
            continue
        if prio not in ("P1", "P2"):
            continue
        if status == "L1":
            actions.append(_action("deepen", f"Run full research on {org['name']}",
                                   f"{label}, score {org.get('opportunity_score')}, from quick research only.", word,
                                   "Web search and news checked, score confirmed.", 5, {"org": org["id"]}, org))
        if not cs:
            actions.append(_action("contact", f"Find the decision-maker at {org['name']}",
                                   f"{label}, score {org.get('opportunity_score')}, and no contact yet.", word,
                                   "One or two named contacts with a source.", 10, {"org": org["id"]}, org))
            continue
        for c in cs:
            if not c.get("email"):
                actions.append(_action("email", f"Find the email for {c['name']}",
                                       f"{c.get('job_title') or 'Contact'} at {org['name']} ({label}) has no email.", word,
                                       "A checked email address.", 3, {"org": org["id"]}, org))
                break
        if tier_of(org.get("city", "")) == 1 and org.get("crm_stage") not in ("IN_CONVERSATION", "PARTNER", "CLIENT"):
            actions.append(_action("meet", f"Suggest an in-person meeting with {org['name']}",
                                   f"{label} in Delhi NCR, close to you, with a named contact.", word,
                                   "A meeting date.", 10, {"org": org["id"]}, org))

    for p in opps:
        if p.get("archived_at"):
            continue
        org = orgs.get(p["org_id"])
        if not org:
            continue
        if p.get("next_action") and p.get("next_action_date") and p["next_action_date"] <= day:
            actions.append(_action("follow-up", p["next_action"], f"Opportunity \"{p['name']}\": date {p['next_action_date']} has come.",
                                   PRIORITY_WORD.get(org.get("priority") or "", "Medium"), "Next step taken.", 15,
                                   {"org": org["id"]}, org))
        elif p.get("stage") == "IDENTIFIED" and not p.get("next_action") and _prospecting_ok(org):
            actions.append(_action("qualify", f"Qualify \"{p['name']}\"", f"At {org['name']}, identified with no next step.",
                                   PRIORITY_WORD.get(org.get("priority") or "", "Medium"),
                                   "Qualified or closed as not a fit.", 10, {"org": org["id"]}, org))

    actions.sort(key=lambda a: (-a["rank"], a["org_name"], a["title"]))
    return actions[:limit]
