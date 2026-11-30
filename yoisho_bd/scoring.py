"""Phase 1 step 1g: the score, worked out in code from stored evidence.

Six factors, weights from your brief (section 8.6), points per TARGETING
section 8. The same inputs always give the same score: every input goes
into a hash stored with the score.

    Japan connection        25   the level from yoisho_bd.japan
    Yoisho relevance        25   opportunities with a source (8 if a verified
                                 fact backs it, 5 if a sourced inference),
                                 and 8 for each one you added to the CRM
    Pillar fit              20   best pillar (High 15, Medium 10, Low 5),
                                 +5 for a second pillar at Medium or High
    Timing and growth       15   dated hiring, expansion or news signals from
                                 the last 12 months (fact 5, inference 3);
                                 an undated verified hiring or expansion fact 2
    Decision-maker access   10   a role named 3, a named person with a
                                 source 3, a verified email 4 (risky 2)
    Relationship potential   5   a partner, strategic, recruitment-source or
                                 student-source role 3 (client 2), a verified
                                 partnership fact 2, a warm path 2

Priority: P1 80 to 100, P2 60 to 79, P3 40 to 59, Monitor below 40.
A Red organization is always Monitor. An organization never researched
scores 0 for what research finds, and says so.

Kept separate: the opportunity score (above), the relationship score (how
strong your existing relationship is), and research confidence (from the
brief).
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta

from yoisho_bd.presets import tier_of
from yoisho_bd.store import Store, today

WEIGHTS = {"japan": 25, "relevance": 25, "pillar": 20, "timing": 15, "access": 10, "relationship": 5}
FACTOR_NAMES = {"japan": "Japan connection", "relevance": "Yoisho relevance", "pillar": "Pillar fit",
                "timing": "Timing and growth", "access": "Decision-maker access",
                "relationship": "Relationship potential"}
JAPAN_POINTS = {"NOT_ASSESSED": 0, "NONE_FOUND": 0, "WEAK": 6, "MODERATE": 13, "STRONG": 20, "VERIFIED": 25}
FIT_POINTS = {"HIGH": 15, "MEDIUM": 10, "LOW": 5}
RELATIONSHIP_POINTS = {"COLD_PROSPECT": 0, "SUPPRESSED": 0, "PREVIOUSLY_CONTACTED": 25,
                       "ACTIVE_RELATIONSHIP": 50, "EXISTING_OPPORTUNITY": 60,
                       "EXISTING_PARTNER": 80, "EXISTING_CLIENT": 90}


def priority_for(total: int, competitor_class: str = "GREEN") -> str:
    if competitor_class == "RED":
        return "MONITOR"
    return "P1" if total >= 80 else "P2" if total >= 60 else "P3" if total >= 40 else "MONITOR"


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def compute(org: dict, brief: dict | None, contacts: list[dict], opportunities: list[dict],
            interactions: list[dict], as_of: date) -> dict:
    """Pure function: same inputs, same result."""
    c = (brief or {}).get("content") or {}
    factors: dict[str, dict] = {}

    def put(key, points, why):
        factors[key] = {"name": FACTOR_NAMES[key], "points": int(min(points, WEIGHTS[key])),
                        "max": WEIGHTS[key], "why": why}

    # Japan connection
    level = org.get("japan_connection") or "NOT_ASSESSED"
    jc = c.get("japan_connection") or {}
    put("japan", JAPAN_POINTS.get(level, 0),
        "Not assessed yet: run research." if level == "NOT_ASSESSED" else
        jc.get("rule") or f"{level.replace('_', ' ').title()}, set by hand.")

    # Yoisho relevance
    pts, parts = 0, []
    for o in c.get("opportunities") or []:
        p = 8 if o.get("label") == "FACT" else 5
        pts += p
        parts.append(f"{o.get('title') or o.get('offer_label')} ({'verified' if p == 8 else 'inference'}, {p})")
    active = [o for o in opportunities if not o.get("archived_at") and o.get("stage") not in ("LOST",)]
    for o in active:
        pts += 8
        parts.append(f"{o['name']} (in your CRM, 8)")
    put("relevance", pts, ("; ".join(parts) + ".") if parts else
        (c.get("no_opportunity") or "No opportunity with a source yet."))

    # Pillar fit
    fits = {p: (org.get(f"{p.lower()}_fit") or "") for p in ("LEARN", "STUDY", "WORK")}
    ranked = sorted(fits.items(), key=lambda kv: -FIT_POINTS.get(kv[1], 0))
    best, second = ranked[0], ranked[1]
    pts = FIT_POINTS.get(best[1], 0)
    why = f"Best pillar {best[0].title()}: {best[1].title() or 'not assessed'}."
    if FIT_POINTS.get(second[1], 0) >= 10:
        pts += 5
        why += f" Second pillar {second[0].title()}: {second[1].title()} (+5)."
    put("pillar", pts, why if pts else "No pillar fit assessed yet.")

    # Timing and growth
    pts, parts = 0, []
    cutoff = as_of - timedelta(days=365)
    signals = [f for f in c.get("findings") or [] if f.get("topic") in ("hiring", "expansion", "news")]
    signals += [x for x in jc.get("evidence") or [] if x.get("kind") in ("EXPANSION", "HIRING")]
    for f in signals:
        if f.get("label") == "UNKNOWN":
            continue
        d = _date(f.get("source_date", ""))
        if d and cutoff <= d <= as_of:
            p = 5 if f["label"] == "FACT" else (3 if f.get("source") else 0)
        elif not d and f["label"] == "FACT" and f.get("topic") in ("hiring", "expansion", None):
            p = 2
        else:
            p = 0
        if p:
            pts += p
            parts.append(f"{f.get('claim', '')[:80]}{' (' + str(d) + ')' if d else ' (undated)'} +{p}")
    put("timing", pts, "; ".join(parts) + "." if parts else "No dated hiring, expansion or news signal in the last 12 months.")

    # Decision-maker access
    pts, parts = 0, []
    dm = (c.get("questions") or {}).get("decision_maker") or {}
    live = [x for x in contacts if not x.get("archived_at")]
    if dm.get("role") and dm.get("label") != "UNKNOWN" or any(x.get("job_title") for x in live):
        pts += 3
        parts.append("role identified +3")
    if dm.get("people") or any(x.get("name") for x in live):
        pts += 3
        parts.append("named person with a source +3")
    statuses = {x.get("verification_status") for x in live if x.get("email")}
    if "VERIFIED" in statuses:
        pts += 4
        parts.append("verified email +4")
    elif "RISKY" in statuses:
        pts += 2
        parts.append("risky email +2")
    put("access", pts, ", ".join(parts).capitalize() + "." if parts else "No decision-maker found yet.")

    # Relationship potential
    pts, parts = 0, []
    role = ((c.get("questions") or {}).get("relationship_role") or {}).get("value", "")
    if role in ("PARTNER", "STRATEGIC", "RECRUITMENT_SOURCE", "STUDENT_SOURCE"):
        pts += 3
        parts.append(f"{role.replace('_', ' ').lower()} role +3")
    elif role == "CLIENT":
        pts += 2
        parts.append("client role +2")
    if any(f.get("topic") == "partnerships" and f.get("label") == "FACT" for f in c.get("findings") or []):
        pts += 2
        parts.append("verified partnership activity +2")
    if org.get("relationship_status") not in ("", "COLD_PROSPECT", "SUPPRESSED", None) or interactions:
        pts += 2
        parts.append("warm path +2")
    put("relationship", pts, ", ".join(parts).capitalize() + "." if parts else "No partnership signal yet.")

    total = sum(f["points"] for f in factors.values())
    prio = priority_for(total, org.get("competitor_class", "GREEN"))
    rel = RELATIONSHIP_POINTS.get(org.get("relationship_status") or "COLD_PROSPECT", 0)
    recent = [i for i in interactions if (_date(i.get("occurred_on", "")) or date.min) >= as_of - timedelta(days=90)]
    rel = min(100, rel + (10 if recent else 0))
    tier = tier_of(org.get("city", ""))
    lines = [f"{f['name']}: {f['points']} of {f['max']}. {f['why']}" for f in factors.values()]
    if org.get("competitor_class") == "RED":
        lines.append("Red: no cold outreach, so priority stays Monitor whatever the score.")
    if not brief:
        lines.append("Not researched yet: run research to score Japan connection, relevance, fit and timing.")
    return {"total": total, "priority": prio, "factors": factors, "relationship_score": rel,
            "territory_tier": tier, "explanation": "\n".join(lines)}


def inputs_hash(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


SCORE_ORG_KEYS = ("japan_connection", "learn_fit", "study_fit", "work_fit", "competitor_class",
                  "relationship_status", "city")


async def score_org(store: Store, org_id: str, *, as_of: date | None = None, brief: dict | None = None) -> dict:
    """``brief`` is the brief being finished; otherwise the latest finished one."""
    as_of = as_of or today()
    org = await store.get_org(org_id)
    brief = brief or await store.latest_brief(org_id, done_only=True)
    contacts = await store.list_contacts(org_id=org_id)
    opps = await store.list_opportunities(org_id=org_id)
    inter = await store.list_interactions(org_id=org_id)
    result = compute(org, brief, contacts, opps, inter, as_of)
    h = inputs_hash({k: org.get(k) for k in SCORE_ORG_KEYS}, brief["id"] if brief else "",
                    [(x["id"], x.get("job_title"), x.get("verification_status"), x.get("archived_at")) for x in contacts],
                    [(x["id"], x.get("stage"), x.get("archived_at")) for x in opps], len(inter), str(as_of))
    row = await store.save_score(org_id, result["total"], result["priority"], result["factors"],
                                 explanation=result["explanation"], inputs_hash=h)
    await store.update_org(org_id, {"relationship_score": result["relationship_score"],
                                    "territory_tier": result["territory_tier"]},
                           actor="system", reason=f"score {row['id']}")
    row["relationship_score"] = result["relationship_score"]
    return row


async def score_all(store: Store) -> int:
    n = 0
    for org in await store.list_orgs(limit=100000):
        await score_org(store, org["id"])
        n += 1
    return n
