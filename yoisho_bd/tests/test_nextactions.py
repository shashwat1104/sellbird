"""Phase 1 step 1i: counts and next actions. Fictional data only."""

import asyncio
from datetime import date, timedelta

import pytest

from yoisho_bd import nextactions
from yoisho_bd.store import Store, today


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def store(tmp_path):
    s = Store(str(tmp_path / "bd.db"))
    run(s.init())
    return s


async def scored(store, name, total, prio, research="L2", **kw):
    org = await store.create_org(name, f"{name.split()[0].lower()}.example.com", **kw)
    await store.save_score(org["id"], total, prio, {})
    return await store.update_org(org["id"], {"research_status": research}, actor="system")


def kinds(actions):
    return [(a["kind"], a["org_name"]) for a in actions]


def test_counts_match_the_database(store):
    async def go():
        a = await store.create_org("Alpha Example", "alpha.example.com", crm_stage="QUALIFIED")
        b = await store.create_org("Beta Example", "beta.example.com")
        await store.save_score(a["id"], 85, "P1", {})
        await store.create_opportunity(a["id"], "Pilot", "LEARN")
        lost = await store.create_opportunity(b["id"], "Old", "WORK", stage="LOST")
        await store.create_task("Call", org_id=a["id"], due_date=(today() - timedelta(days=1)).isoformat())
        await store.create_task("Later", due_date=(today() + timedelta(days=3)).isoformat())
        await store.update_org(b["id"], {"research_status": "L1"}, actor="system")
        c = await store.create_org("Gone Example", "gone.example.com")
        await store.archive_org(c["id"], reason="test")
        return await store.counts()
    c = run(go())
    assert c["organizations"] == 2 and c["qualified"] == 1 and c["p1"] == 1
    assert c["active_opportunities"] == 1 and c["tasks_due"] == 1
    assert c["researched"] == 1 and c["added_7_days"] == 2


def test_next_actions_order_and_reasons(store):
    async def go():
        p1 = await scored(store, "Alpha Example", 85, "P1", city="Gurugram")
        p2 = await scored(store, "Beta Example", 65, "P2", research="L1")
        await store.create_contact(p2["id"], "Bea Example", source="example event", job_title="HR Head")
        new = await store.create_org("Gamma Example", "gamma.example.com")
        await store.create_task("Send brochure", org_id=new["id"], due_date=today().isoformat(), priority="HIGH")
        return await nextactions.build(store, limit=10)
    acts = run(go())
    k = kinds(acts)
    assert k[0] == ("task", "Gamma Example")
    assert ("research", "Gamma Example") in k
    assert ("contact", "Alpha Example") in k
    assert ("deepen", "Beta Example") in k and ("email", "Beta Example") in k
    assert k.index(("contact", "Alpha Example")) < k.index(("deepen", "Beta Example"))
    for a in acts:
        assert a["why"] and a["outcome"] and a["minutes"] and a["target"] and a["priority"]


def test_no_prospecting_for_red_or_partners(store):
    async def go():
        red = await scored(store, "Red Example", 90, "P1")
        await store.set_competitor_class(red["id"], "RED", reason="competitor")
        partner = await scored(store, "Partner Example", 90, "P1")
        await store.set_relationship_status(partner["id"], "EXISTING_PARTNER")
        await store.update_org(partner["id"], {"next_action": "Quarterly review",
                                               "next_action_date": today().isoformat()})
        return await nextactions.build(store, limit=10)
    k = kinds(run(go()))
    assert all(name != "Red Example" for _, name in k)
    assert k == [("follow-up", "Partner Example")]


def test_delhi_meeting_and_qualify(store):
    async def go():
        org = await scored(store, "Delta Example", 70, "P2", city="Noida")
        await store.create_contact(org["id"], "Dee Example", source="example event", email="dee@delta.example.com",
                                   email_source="website")
        await store.create_opportunity(org["id"], "Corporate batch", "LEARN")
        return await nextactions.build(store, limit=10)
    k = kinds(run(go()))
    assert ("meet", "Delta Example") in k and ("qualify", "Delta Example") in k


def test_limit_is_five_by_default(store):
    async def go():
        for i in range(8):
            await store.create_org(f"Org{i} Example", f"org{i}.example.com")
        return await nextactions.build(store)
    assert len(run(go())) == 5
