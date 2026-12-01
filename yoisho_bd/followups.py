"""Follow-ups and outreach tracking (Phase 2, steps 2e and 2f).

Runs as a tick step in the Yoisho work cycle, after Sellbird has read replies
and sent what was due:

1. Sent and not sent. An approved draft whose Outbox email went out becomes
   SENT; one Sellbird cancelled or failed becomes NOT_SENT with the reason.
   A first email that went out marks its organization Previously contacted
   (TARGETING: no further cold first emails there) and sets last contact.
2. Stop. Follow-ups waiting for you (or being written) stop when the person
   replied, opted out, bounced, was suppressed, or a colleague replied.
   Sellbird applies the same stops again at send time.
3. Draft the next follow-up, at most one per cycle: up to 2 after a first
   email, dated 5 then 7 business days after the email before it. Claude
   writes it early, so it waits for your approval ahead of its date; Sellbird
   holds it until then, inside the person's office hours.

``status_for`` gives each contact one outreach status for the screens:
Draft, Approved, Sent, Follow-up due, Replied, Bounced, Opted out, Closed.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from yoisho_bd import outreach
from yoisho_bd.store import Store

logger = logging.getLogger("yoisho.followups")

GAP_DAYS = {2: 5, 3: 7}          # business days after the email before
STOPPED_REASONS = {"replied": "they replied", "opted_out": "they opted out", "lost": "they said no",
                   "meeting": "a meeting is booked", "closed": "closed"}


def add_business_days(start: date, days: int) -> date:
    d = start
    while days > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days -= 1
    return d


def send_after(prev_sent_at: str, step: int) -> str:
    sent = datetime.fromisoformat(str(prev_sent_at)[:19])
    day = add_business_days(sent.date(), GAP_DAYS.get(step, 7))
    return datetime.combine(day, sent.time()).isoformat(timespec="seconds")


async def stop_reason(state, contact: dict) -> str:
    """Why this person gets no more follow-ups, or ""."""
    from sellbird.agents.sender import STOP_STATUSES
    pid = contact.get("sellbird_prospect_id") or ""
    prospect = await state.get_prospect(pid) if pid else None
    if prospect is None:
        return ""
    if prospect.status in STOP_STATUSES:
        return STOPPED_REASONS.get(prospect.status, prospect.status)
    if (prospect.email_status or "") == "invalid":
        return "the address bounced"
    suppressed = await state.is_suppressed(prospect.email)
    if suppressed:
        return f"suppressed ({suppressed})"
    colleague = await state.colleague_who_replied(prospect.id)
    if colleague:
        return f"a colleague replied ({colleague})"
    return ""


async def tick(store: Store, state, *, brain=None, write: bool = True) -> dict:
    report = {"sent": 0, "not_sent": 0, "stopped": 0, "drafted": 0}
    # 1. what happened to approved emails
    for d in await store.list_drafts(status="APPROVED"):
        item = await state.get_outbox_item(d["outbox_id"]) if d["outbox_id"] else None
        if item is None:
            continue
        if item["status"] == "sent":
            await store.update_draft(d["id"], {"status": "SENT"}, actor="system", reason="sent")
            today = str(item.get("sent_at") or "")[:10] or date.today().isoformat()
            await store.update_contact(d["contact_id"], {"last_contact": today}, actor="system", reason="email sent")
            org = await store.get_org(d["org_id"])
            if int(d["step"]) == 1 and org.get("relationship_status") == "COLD_PROSPECT":
                await store.set_relationship_status(org["id"], "PREVIOUSLY_CONTACTED", actor="system",
                                                    note=f"first email sent {today} ({d['id']})")
            await store.update_org(org["id"], {"last_contact": today}, actor="system", reason="email sent")
            report["sent"] += 1
        elif item["status"] in ("cancelled", "failed"):
            await store.update_draft(d["id"], {"status": "NOT_SENT", "error": (item.get("error") or item["status"])[:300]},
                                     actor="system", reason="Sellbird did not send it")
            report["not_sent"] += 1
    # 2. stops
    for status in ("DRAFT", "WRITING"):
        for d in await store.list_drafts(status=status):
            if int(d["step"]) <= 1:
                continue
            why = await stop_reason(state, await store.get_contact(d["contact_id"]))
            if why:
                await store.update_draft(d["id"], {"status": "STOPPED", "error": f"Stopped: {why}"},
                                         actor="system", reason="follow-up stopped")
                report["stopped"] += 1
    # 3. the next follow-up, one per cycle
    if write:
        for d in await store.list_drafts(status="SENT"):
            if int(d["step"]) < 1:
                continue
            step = int(d["step"]) + 1
            if step > outreach.MAX_STEP:
                continue
            chain = await store.list_drafts(chain_id=d["chain_id"])
            if any(int(x["step"]) >= step for x in chain):
                continue
            contact = await store.get_contact(d["contact_id"])
            if await stop_reason(state, contact):
                continue
            org = await store.get_org(d["org_id"])
            if outreach.blockers(org, contact, {"ok": True}, step):
                continue
            item = await state.get_outbox_item(d["outbox_id"])
            first = min(chain, key=lambda x: int(x["step"]))
            subject = first["subject"] if first["subject"].lower().startswith("re:") else f"Re: {first['subject']}"
            new = await store.create_draft(d["contact_id"], language=d["language"], step=step,
                                           chain_id=d["chain_id"], send_after=send_after(item["sent_at"], step),
                                           subject=subject)
            await outreach.write(store, new["id"], brain=brain)
            await store.create_task(f"Review follow-up {step - 1} for {contact['name']}", actor="system",
                                    org_id=d["org_id"], contact_id=d["contact_id"], task_type="Follow-up",
                                    priority="MEDIUM", due_date=date.today().isoformat(),
                                    notes=f"Draft {new['id']} waits in Emails. Approved, it goes out on or after {new['send_after']}.")
            report["drafted"] += 1
            break
    return report


def status_for(drafts: list[dict], stopped: str = "") -> str:
    """One outreach status for a contact, from its drafts (newest first or any order)."""
    drafts = [d for d in drafts if int(d.get("step") or 0) >= 1]
    if not drafts:
        return ""
    if stopped:
        return {"they replied": "Replied", "they opted out": "Opted out", "the address bounced": "Bounced"}.get(
            stopped, "Replied" if stopped.startswith("a colleague") else "Closed")
    by_step = sorted(drafts, key=lambda x: (int(x["step"]), x["created_at"]))
    last = by_step[-1]
    sent = [x for x in by_step if x["status"] == "SENT"]
    if last["status"] in ("DRAFT", "WRITING") and int(last["step"]) > 1:
        return "Follow-up due"
    if last["status"] in ("DRAFT", "WRITING"):
        return "Draft"
    if last["status"] == "APPROVED":
        return "Approved"
    if last["status"] == "SENT":
        return "Closed" if int(last["step"]) >= outreach.MAX_STEP else "Sent"
    if sent:
        return "Sent"
    return "Closed"


async def tick_step(ctx) -> None:
    """The registered tick step: one pass with the work cycle's state."""
    from yoisho_bd import api
    report = await tick(await api.store(), ctx.state)
    if any(report.values()):
        logger.info("Yoisho follow-ups: %s", report)
