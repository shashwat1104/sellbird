"""Phase 2 steps 2e and 2f: follow-ups and outreach status. Fictional data only."""

import asyncio
from datetime import date

import pytest

from yoisho_bd import followups, outreach, signature
from yoisho_bd.store import Store
from yoisho_bd.tests.test_outreach import GOOD, Brain

FOLLOW = {**GOOD, "subject": "ignored", "body": "Hello Sam,\n\nOne more thought on Japanese training for your team. Happy to share a short plan."}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def world(tmp_path, monkeypatch):
    from sellbird.state import StateManager
    monkeypatch.setattr(signature, "load", lambda path=None: "Regards,\nAlex Example")
    s = Store(str(tmp_path / "bd.db"))
    run(s.init())
    st = StateManager(str(tmp_path / "sellbird.db"))
    run(st.init_db())

    async def setup():
        org = await s.create_org("Example Motors India", "https://www.example.com", country="India")
        c = await s.create_contact(org["id"], "Sam Example", email="sam@example.com", email_source="test",
                                   verification_status="VERIFIED", source="test")
        b = await s.create_brief(org["id"], "L1")
        await s.finish_brief(b["id"], {"summary": "x"})
        d = await outreach.start(s, c["id"], brain=Brain(GOOD), sender_name="Alex Example")
        await outreach.wait(d["id"])
        d = await outreach.approve(s, st, d["id"])
        return org, c, d
    org, c, first = run(setup())
    return s, st, org, c, first


def mark_sent(st, outbox_id, when="2026-12-15T10:00:00"):
    run(st.update_outbox_item(outbox_id, status="sent", sent_at=when))


def test_business_days():
    assert followups.add_business_days(date(2026, 12, 15), 5) == date(2026, 12, 22)   # Tue -> next Tue
    assert followups.add_business_days(date(2026, 12, 18), 1) == date(2026, 12, 21)   # Fri -> Mon
    assert followups.send_after("2026-12-15T10:00:00", 2) == "2026-12-22T10:00:00"
    assert followups.send_after("2026-12-22T10:00:00", 3) == "2026-12-31T10:00:00"


def test_sent_marks_org_and_drafts_follow_up(world):
    s, st, org, c, first = world
    mark_sent(st, first["outbox_id"])
    report = run(followups.tick(s, st, brain=Brain(FOLLOW)))
    assert report["sent"] == 1 and report["drafted"] == 1
    assert run(s.get_draft(first["id"]))["status"] == "SENT"
    o = run(s.get_org(org["id"]))
    assert o["relationship_status"] == "PREVIOUSLY_CONTACTED" and o["last_contact"] == "2026-12-15"
    chain = run(s.list_drafts(chain_id=first["chain_id"]))
    follow = [d for d in chain if d["step"] == 2][0]
    assert follow["status"] == "DRAFT" and follow["subject"] == "Re: " + GOOD["subject"]
    assert follow["send_after"] == "2026-12-22T10:00:00" and follow["problems"] == []
    assert run(followups.tick(s, st, brain=Brain(FOLLOW)))["drafted"] == 0   # one per step only
    task = run(s.list_tasks(status="", org_id=org["id"]))[0]
    assert task["title"] == "Review follow-up 1 for Sam Example" and task["task_type"] == "Follow-up"
    assert follow["id"] in task["notes"]


def test_follow_up_approval_waits_for_its_date(world):
    s, st, org, c, first = world
    mark_sent(st, first["outbox_id"])
    run(followups.tick(s, st, brain=Brain(FOLLOW)))
    follow = [d for d in run(s.list_drafts(chain_id=first["chain_id"])) if d["step"] == 2][0]
    run(st.update_prospect_status(run(s.get_contact(c["id"]))["sellbird_prospect_id"], "contacted"))
    done = run(outreach.approve(s, st, follow["id"]))
    item = run(st.get_outbox_item(done["outbox_id"]))
    assert item["step"] == 2 and item["send_at"].startswith("2026-12-22") and item["campaign_id"] == f"yoisho-{first['chain_id']}"


def test_reply_stops_waiting_follow_up(world):
    s, st, org, c, first = world
    mark_sent(st, first["outbox_id"])
    run(followups.tick(s, st, brain=Brain(FOLLOW)))
    run(st.update_prospect_status(run(s.get_contact(c["id"]))["sellbird_prospect_id"], "replied"))
    report = run(followups.tick(s, st, brain=Brain(FOLLOW)))
    assert report["stopped"] == 1
    follow = [d for d in run(s.list_drafts(chain_id=first["chain_id"])) if d["step"] == 2][0]
    assert follow["status"] == "STOPPED" and "replied" in follow["error"]
    assert followups.status_for(run(s.list_drafts(contact_id=c["id"])), "they replied") == "Replied"


@pytest.mark.parametrize("why", ["bounce", "suppressed"])
def test_bounce_or_suppression_means_no_follow_up(world, why):
    s, st, org, c, first = world
    mark_sent(st, first["outbox_id"])
    pid = run(s.get_contact(c["id"]))["sellbird_prospect_id"]
    if why == "bounce":
        run(st.update_prospect_email(pid, "sam@example.com", "invalid"))
    else:
        run(st.add_suppression("address", "sam@example.com", reason="opted_out", source="test"))
    assert run(followups.tick(s, st, brain=Brain(FOLLOW)))["drafted"] == 0


def test_cancelled_email_is_not_sent(world):
    s, st, org, c, first = world
    run(st.update_outbox_item(first["outbox_id"], status="cancelled", error="suppressed (opted_out)"))
    run(followups.tick(s, st, brain=Brain(FOLLOW)))
    d = run(s.get_draft(first["id"]))
    assert d["status"] == "NOT_SENT" and "opted_out" in d["error"]
    assert run(s.get_org(org["id"]))["relationship_status"] == "COLD_PROSPECT"


def test_at_most_two_follow_ups(world):
    s, st, org, c, first = world
    pid = run(s.get_contact(c["id"]))["sellbird_prospect_id"]
    mark_sent(st, first["outbox_id"])
    for step in (2, 3):
        run(followups.tick(s, st, brain=Brain(FOLLOW)))
        f = [d for d in run(s.list_drafts(chain_id=first["chain_id"])) if d["step"] == step][0]
        run(st.update_prospect_status(pid, "contacted"))
        f = run(outreach.approve(s, st, f["id"]))
        mark_sent(st, f["outbox_id"], "2026-12-31T10:00:00")
    report = run(followups.tick(s, st, brain=Brain(FOLLOW)))
    assert report["drafted"] == 0
    assert followups.status_for(run(s.list_drafts(contact_id=c["id"]))) == "Closed"


def test_send_rule_allows_follow_up_but_not_new_first_email(world):
    from sellbird.send_hooks import Cancel, SendCheck
    s, st, org, c, first = world
    mark_sent(st, first["outbox_id"])
    run(followups.tick(s, st, brain=Brain(FOLLOW)))
    prospect = run(st.get_prospect(run(s.get_contact(c["id"]))["sellbird_prospect_id"]))

    async def factory():
        return s
    rule = outreach.send_rule_for(factory)
    check = lambda step: SendCheck(item={"kind": "sequence", "step": step}, prospect=prospect, config=None, state=st)
    assert run(rule(check(2))) is None
    assert isinstance(run(rule(check(1))), Cancel)


def test_status_labels():
    d = lambda step, status: {"step": step, "status": status, "created_at": f"2026-12-0{step}"}
    assert followups.status_for([d(1, "DRAFT")]) == "Draft"
    assert followups.status_for([d(1, "APPROVED")]) == "Approved"
    assert followups.status_for([d(1, "SENT")]) == "Sent"
    assert followups.status_for([d(1, "SENT"), d(2, "DRAFT")]) == "Follow-up due"
    assert followups.status_for([d(1, "SENT")], "the address bounced") == "Bounced"
    assert followups.status_for([d(1, "SENT")], "they opted out") == "Opted out"
    assert followups.status_for([]) == ""
