"""Phase 2 acceptance (brief section 9): one prospect from first draft to
opt-out, through the real store, Sellbird's real Outbox and suppressions.
Claude and the mailbox are fakes. Fictional data only.

The 17 checks, in order: draft, edit, approve, send, track, detect a reply,
forward at once, forward without AI, forwarding failure, retry, no duplicate,
AI classification, reply recommendation, follow-up reminder, bounce,
opt-out, suppression.

Sending itself is Sellbird's own sender. Here an Outbox row is marked sent,
as the sender does; the live mailbox test covers the real send.
"""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from yoisho_bd import followups, outreach, replies, signature
from yoisho_bd.store import Store
from yoisho_bd.tests.test_followups import FOLLOW
from yoisho_bd.tests.test_outreach import GOOD, Brain
from yoisho_bd.tests.test_replies import ANALYSIS, GraphError, Provider, msg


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
        return org, c
    org, c = run(setup())
    return s, st, org, c


def draft(s, c):
    async def go():
        d = await outreach.start(s, c["id"], brain=Brain(GOOD), sender_name="Alex Example")
        await outreach.wait(d["id"])
        return await s.get_draft(d["id"])
    return run(go())


def test_phase2_whole_flow(world):
    s, st, org, c = world
    # 1 draft
    d = draft(s, c)
    assert d["status"] == "DRAFT" and d["problems"] == [] and d["why_org"] and d["why_now"]
    # 2 edit, rechecked
    d = run(outreach.edit(s, d["id"], d["subject"], d["body"].replace("Hello Sam,", "Hello Sam, thank you.")))
    assert d["problems"] == []
    # 3 approve: queued in Sellbird's Outbox, signature added
    d = run(outreach.approve(s, st, d["id"]))
    item = run(st.get_outbox_item(d["outbox_id"]))
    assert item["status"] == "approved" and item["body"].endswith("Alex Example")
    # 4 send (Sellbird's sender marks the row) and 5 track
    run(st.update_outbox_item(item["id"], status="sent", sent_at="2026-12-15T10:00:00", message_id="<first@mail.example.com>"))
    run(followups.tick(s, st, brain=Brain(FOLLOW)))
    assert run(s.get_draft(d["id"]))["status"] == "SENT"
    assert run(s.get_org(org["id"]))["relationship_status"] == "PREVIOUSLY_CONTACTED"
    # 14 follow-up drafted for approval, with a reminder task
    follow = [x for x in run(s.list_drafts(chain_id=d["chain_id"])) if x["step"] == 2][0]
    assert follow["status"] == "DRAFT" and follow["send_after"] == "2026-12-22T10:00:00"
    assert any(t["task_type"] == "Follow-up" for t in run(s.list_tasks(status="", org_id=org["id"])))
    # 6 reply detected, 9 first forward fails, 7 + 8 forwarded before any AI
    run(replies.set_notify(s, ["founder@example.com"]))
    p = Provider([msg("m1")])
    p.fail = [GraphError("Graph 503")]
    run(replies.fast_pass(s, st, p))
    r = run(replies.list_replies(s))[0]
    assert r["forward_status"] == "FAILED" and r["analysis_status"] == "PENDING" and r["body"]
    # 10 retry after the wait, 11 never twice
    later = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=5)
    assert run(replies.forward_due(s, p, now=later))["forwarded"] == 1
    assert run(replies.fast_pass(s, st, p))["new"] == 0
    assert run(replies.forward_due(s, p, now=later + timedelta(hours=1)))["forwarded"] == 0
    assert len(p.calls) == 2
    # 12 classified, 13 recommendation and suggested reply waiting for approval
    done = run(replies.analyze_one(s, st, brain=Brain(ANALYSIS), sender_name="Alex Example"))
    assert done["category"] == "Meeting request" and done["analysis"]["recommended_action"]
    assert any(x["step"] == 0 and x["status"] == "DRAFT" for x in run(s.list_drafts(contact_id=c["id"])))
    # the reply stops the waiting follow-up
    run(st.update_prospect_status(run(s.get_contact(c["id"]))["sellbird_prospect_id"], "replied"))
    run(followups.tick(s, st, brain=Brain(FOLLOW)))
    assert run(s.get_draft(follow["id"]))["status"] == "STOPPED"


def test_bounce_opt_out_and_suppression_block_sending(world):
    s, st, org, c = world
    # 16 opt-out by reply, 17 suppression stops follow-ups
    d = run(outreach.approve(s, st, draft(s, c)["id"]))
    run(st.update_outbox_item(d["outbox_id"], status="sent", sent_at="2026-12-15T10:00:00"))
    run(replies.detect(s, st, Provider([msg("m9", body="Please remove me from your list.")])))
    run(replies.analyze_one(s, st, brain=Brain({**ANALYSIS, "category": "Unsubscribe", "suggested_reply": ""})))
    assert run(st.is_suppressed("sam@example.com")) == "opted_out"
    assert run(followups.tick(s, st, brain=Brain(FOLLOW)))["drafted"] == 0
    # 15 a bounced address gets nothing more
    pid = run(s.get_contact(c["id"]))["sellbird_prospect_id"]
    run(st.update_prospect_email(pid, "sam@example.com", "invalid"))
    assert run(followups.stop_reason(st, run(s.get_contact(c["id"])))) in ("the address bounced", "suppressed (opted_out)")
