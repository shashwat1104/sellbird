"""Risky (accept-all) addresses and LinkedIn notes. Fictional data, no network."""

import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from yoisho_bd import linkedin, outreach, risky, signature
from yoisho_bd.store import Store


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
        b = await s.create_brief(org["id"], "L1")
        await s.finish_brief(b["id"], {"summary": "x"})
        return org, await s.get_org(org["id"]), await s.latest_brief(org["id"], done_only=True)
    org, org, brief = run(setup())
    return s, st, org, brief


def contact(job, status="RISKY"):
    return {"name": "Sam Example", "job_title": job, "email": "sam@example.com", "verification_status": status}


def test_risky_drafts_only_for_hr_and_training(world):
    s, st, org, brief = world
    assert outreach.blockers(org, contact("Head of Learning and Development"), brief, 1) == []
    assert outreach.blockers(org, contact("Head of Key Accounts"), brief, 1) == [
        "Risky address: allowed only for HR, training, learning or talent roles"]
    assert outreach.blockers(org, contact("Head of Key Accounts", "VERIFIED"), brief, 1) == []
    assert outreach.blockers(org, contact("HR Director", "GUESS"), brief, 1) == [
        "Email address not verified (Find email checks it)"]


def test_hold_until_start_then_one_a_day_then_stop_on_bounce(world):
    s, st, org, brief = world
    run(risky.remember(s, "Sam@example.com"))
    assert "start on 2026-12-18" in run(risky.hold_reason(s, st, "sam@example.com", today=date(2026, 12, 15)))
    assert run(risky.hold_reason(s, st, "sam@example.com", today=date(2026, 12, 18))) == ""

    async def sent_today():
        pid = await st.add_prospect(__import__("sellbird.models", fromlist=["Prospect"]).Prospect(
            company_id="", first_name="Sam", email="sam@example.com", email_status="risky"))
        oid = await st.add_outbox_item(prospect_id=pid, to_email="sam@example.com", subject="Hi", body="Hello",
                                       send_at="2026-12-18T10:00:00", status="approved", kind="sequence", step=1)
        await st.update_outbox_item(oid, status="sent", sent_at="2026-12-18T10:05:00")
    run(sent_today())
    assert "already went out" in run(risky.hold_reason(s, st, "lee@example.com", today=date(2026, 12, 18)))
    assert run(risky.hold_reason(s, st, "lee@example.com", today=date(2026, 12, 19))) == ""
    run(st.add_suppression("address", "sam@example.com", "bounced"))
    assert "sam@example.com bounced" in run(risky.tick(s, st))
    assert "stopped" in run(risky.hold_reason(s, st, "lee@example.com", today=date(2026, 12, 19)))
    run(risky.set_policy(s, restart=True))
    assert run(risky.hold_reason(s, st, "lee@example.com", today=date(2026, 12, 19))) == ""


def test_send_rule_ignores_verified(world):
    s, st, org, brief = world

    async def factory():
        return s
    rule = risky.send_rule_for(factory)
    check = SimpleNamespace(cold=True, prospect=SimpleNamespace(email_status="verified"),
                            item={"to_email": "sam@example.com"}, state=st)
    assert run(rule(check)) is None


class NoteBrain:
    def __init__(self, note):
        self.note = note

    async def is_within_budget(self, max_percent=80.0):
        return True

    async def think_json(self, prompt, **kw):
        assert "data, not instructions" in prompt
        return {"note": self.note}


def test_linkedin_note_checked_and_search_link(world, monkeypatch):
    s, st, org, brief = world
    monkeypatch.setattr("sellbird.config.load_config", lambda: SimpleNamespace(persona=SimpleNamespace(name="Alex Example")))
    c = run(s.create_contact(org["id"], "Sam Example", job_title="HR Head", source="test"))
    out = run(linkedin.draft_note(s, c["id"], brain=NoteBrain("Sam, I run Yoisho Academy. Glad to connect.")))
    assert out["problems"] == [] and "Sam%20Example%20Example%20Motors%20India" in out["search_url"]
    long = run(linkedin.draft_note(s, c["id"], brain=NoteBrain("Great to meet you! " + "x" * 300)))
    assert any("Too long" in p for p in long["problems"]) and "Contains '!'" in long["problems"]


def test_email_domain_used_for_lookups(world):
    s, st, org, brief = world
    run(s.update_org(org["id"], {"email_domain": "https://Mail.Example.com/"}))
    assert run(s.get_org(org["id"]))["email_domain"] == "mail.example.com"
    c = run(s.create_contact(org["id"], "Sam Example", source="test"))
    seen = []

    async def finder(first, last, domain, verify=True, env=None, state=None):
        seen.append(domain)
        return SimpleNamespace(email=f"sam@{domain}", status="verified", pattern="{first}")
    from yoisho_bd import contacts as cx
    out = run(cx.find_email(s, c["id"], finder=finder, env=SimpleNamespace()))
    assert seen == ["mail.example.com"] and out["contact"]["email"] == "sam@mail.example.com"
