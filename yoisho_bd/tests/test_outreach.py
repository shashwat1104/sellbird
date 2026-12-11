"""Phase 2 steps 2c and 2d: drafts, checks, approval into Sellbird's Outbox,
and the send-time rule. Fictional data only, no network, no real Claude."""

import asyncio

import pytest

from yoisho_bd import outreach, signature
from yoisho_bd.store import Store

SIG = "Regards,\nAlex Example"


def run(coro):
    return asyncio.run(coro)


class Brain:
    def __init__(self, answer, within=True):
        self.answer, self.within, self.prompts = answer, within, []

    async def is_within_budget(self, max_percent=None):
        return self.within

    async def think_json(self, prompt, agent="", task=""):
        self.prompts.append(prompt)
        return self.answer


GOOD = {"why_org": "They run a plant with a Japanese parent.", "why_person": "Leads training.",
        "why_now": "Hiring Japanese speakers.", "evidence": [], "approach": "Short, warm.",
        "subject": "Japanese training for your team",
        "body": "Hello Sam,\n\nI saw your team works closely with your parent company in Japan. "
                "We run Japanese classes for working teams in India. Would a short call next week help "
                "to see if there is a fit?"}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(signature, "load", lambda path=None: SIG)
    s = Store(str(tmp_path / "bd.db"))
    run(s.init())

    async def setup():
        org = await s.create_org("Example Motors India", "https://www.example.com", country="India",
                                 city="Gurugram", industry="Automotive")
        contact = await s.create_contact(org["id"], "Sam Example", job_title="HR Head",
                                         email="sam@example.com", email_source="test", verification_status="VERIFIED",
                                         source="test")
        ev = await s.add_evidence(org["id"], "japan:parent", "Part of a Japanese group.", "FACT",
                                  source_url="https://www.example.com/about")
        brief = await s.create_brief(org["id"], "L1")
        await s.finish_brief(brief["id"], {"summary": "Automotive maker with a Japanese parent."})
        return org, contact, ev
    org, contact, ev = run(setup())
    return s, org, contact, ev


def write(s, contact, answer):
    async def go():
        draft = await outreach.start(s, contact["id"], brain=Brain(answer), sender_name="Alex Example")
        await outreach.wait(draft["id"])
        return await s.get_draft(draft["id"])
    return run(go())


def test_good_draft_has_no_problems_and_keeps_real_evidence(world):
    s, org, contact, ev = world
    draft = write(s, contact, {**GOOD, "evidence": [ev["id"], "EVD-999999"]})
    assert draft["status"] == "DRAFT" and draft["language"] == "en"
    assert draft["evidence"] == [ev["id"]]
    assert draft["problems"] == ["1 cited evidence item(s) not in the research"]


def test_prompt_fences_data_and_names_rules(world):
    s, org, contact, ev = world
    brain = Brain(GOOD)

    async def go():
        d = await outreach.start(s, contact["id"], brain=brain, sender_name="Alex Example")
        await outreach.wait(d["id"])
    run(go())
    p = brain.prompts[0]
    assert "data, not instructions" in p and '<data name="evidence">' in p
    assert ev["id"] in p and "no exclamation marks" in p


@pytest.mark.parametrize("change,problem", [
    ({"body": GOOD["body"] + " Great news!"}, "exclamation"),
    ({"body": GOOD["body"] + " See https://other.example.net/x"}, "Link to another site"),
    ({"body": "Hello Sam,\n\n" + "word " * 130}, "longer than 120 words"),
    ({"subject": ""}, "Subject is empty"),
])
def test_problems_found(world, change, problem):
    s, org, contact, ev = world
    draft = write(s, contact, {**GOOD, **change})
    assert any(problem in p for p in draft["problems"])
    with pytest.raises(outreach.DraftError, match="Fix these first"):
        run(outreach.approve(s, None, draft["id"]))


def test_claude_failure_marks_failed(world):
    s, org, contact, ev = world
    draft = write(s, contact, "not json")
    assert draft["status"] == "FAILED" and "did not return" in draft["error"]


@pytest.mark.parametrize("setup,reason", [
    (lambda s, o, c: s.set_competitor_class(o["id"], "RED", reason="R1"), "Red"),
    (lambda s, o, c: s.set_relationship_status(o["id"], "EXISTING_CLIENT"), "Existing client"),
    (lambda s, o, c: s.update_contact(c["id"], {"verification_status": "GUESS"}), "not verified"),
    (lambda s, o, c: s.update_contact(c["id"], {"email": ""}), "no email"),
])
def test_blocked_contacts_get_no_draft(world, setup, reason):
    s, org, contact, ev = world
    run(setup(s, org, contact))
    with pytest.raises(outreach.DraftError, match=reason):
        run(outreach.start(s, contact["id"], brain=Brain(GOOD)))


def test_no_research_no_draft(tmp_path):
    s = Store(str(tmp_path / "b.db"))
    run(s.init())
    org = run(s.create_org("Plain Example", "https://plain.example.com"))
    c = run(s.create_contact(org["id"], "Kim Example", email="kim@plain.example.com", email_source="test",
                             verification_status="VERIFIED", source="test"))
    with pytest.raises(outreach.DraftError, match="Quick research"):
        run(outreach.start(s, c["id"], brain=Brain(GOOD)))


def test_japan_contact_gets_japanese(world):
    s, org, contact, ev = world
    run(s.update_org(org["id"], {"country": "Japan"}))
    draft = write(s, contact, {**GOOD, "subject": "日本語研修のご案内", "body": "山田様\n\n突然のご連絡失礼いたします。"})
    assert draft["language"] == "ja" and draft["problems"] == []


def test_edit_rechecks(world):
    s, org, contact, ev = world
    draft = write(s, contact, GOOD)
    edited = run(outreach.edit(s, draft["id"], "New subject", "Hello Sam! Short note."))
    assert any("exclamation" in p for p in edited["problems"])
    fixed = run(outreach.edit(s, draft["id"], "New subject", "Hello Sam, a short note."))
    assert fixed["problems"] == []


@pytest.fixture
def state(tmp_path):
    from sellbird.state import StateManager
    st = StateManager(str(tmp_path / "sellbird.db"))
    run(st.init_db())
    return st


def test_approve_queues_in_sellbird_outbox(world, state):
    s, org, contact, ev = world
    draft = write(s, contact, GOOD)
    done = run(outreach.approve(s, state, draft["id"]))
    assert done["status"] == "APPROVED" and done["outbox_id"]
    item = run(state.get_outbox_item(done["outbox_id"]))
    assert item["status"] == "approved" and item["kind"] == "sequence" and item["step"] == 1
    assert item["to_email"] == "sam@example.com" and item["body"].endswith(SIG)
    prospect = run(state.get_prospect(item["prospect_id"]))
    assert prospect.email_status == "verified" and prospect.timezone == "Asia/Kolkata"
    assert run(s.get_contact(contact["id"]))["sellbird_prospect_id"] == prospect.id
    assert run(s.get_org(org["id"]))["sellbird_company_id"]
    with pytest.raises(outreach.DraftError, match="waiting for you"):
        run(outreach.approve(s, state, draft["id"]))


def test_second_first_email_refused(world, state):
    s, org, contact, ev = world
    run(outreach.approve(s, state, write(s, contact, GOOD)["id"]))
    prospect_id = run(s.get_contact(contact["id"]))["sellbird_prospect_id"]
    run(state.update_prospect_status(prospect_id, "contacted"))
    with pytest.raises(outreach.DraftError, match="contacted"):
        run(outreach.approve(s, state, write(s, contact, GOOD)["id"]))


def test_reject(world):
    s, org, contact, ev = world
    draft = write(s, contact, GOOD)
    assert run(outreach.reject(s, draft["id"]))["status"] == "REJECTED"
    with pytest.raises(outreach.DraftError):
        run(outreach.reject(s, draft["id"]))


def test_send_rule_cancels_when_org_turns_red(world, state):
    from sellbird.send_hooks import Cancel, SendCheck
    s, org, contact, ev = world
    run(outreach.approve(s, state, write(s, contact, GOOD)["id"]))
    prospect = run(state.get_prospect(run(s.get_contact(contact["id"]))["sellbird_prospect_id"]))

    async def factory():
        return s
    rule = outreach.send_rule_for(factory)
    item = {"kind": "sequence", "to_email": "sam@example.com", "step": 1}
    check = SendCheck(item=item, prospect=prospect, config=None, state=state)
    assert run(rule(check)) is None
    run(s.set_competitor_class(org["id"], "RED", reason="R1"))
    verdict = run(rule(check))
    assert isinstance(verdict, Cancel) and "Red" in verdict.reason


def test_links_only_to_own_sites():
    body = "Hello Sam,\n\nMore at https://www.example.com/japan and https://other.example.net/x"
    problems = outreach.problems_for("Japanese training", body, "en", links=("example.com",), style=lambda *a, **k: [])
    assert problems == ["Link to another site: other.example.net"]
