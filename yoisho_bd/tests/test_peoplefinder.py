"""People finder: fictional data, fake Hunter, fake email finder."""

import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from yoisho_bd import peoplefinder as pf
from yoisho_bd.store import Store


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def store(tmp_path):
    s = Store(str(tmp_path / "bd.db"))
    run(s.init())
    return s


def hunter_with(people, listed=None):
    calls = []

    async def hunter(org, env=None, state=None):
        calls.append(org["id"])
        return {"domain": org["domain"], "people": people, "listed": listed if listed is not None else len(people)}
    hunter.calls = calls
    return hunter


async def finder(first, last, domain, verify=True, env=None, state=None):
    return SimpleNamespace(email=f"{first.lower()}@{domain}", status="verified", pattern="{first}")


P = [{"name": "Lee Example", "title": "Head of HR", "email": "lee@example.com", "verification": "RISKY", "hunter_confidence": 90},
     {"name": "Kim Example", "title": "Director", "email": "kim@example.com", "verification": "VERIFIED", "hunter_confidence": 70},
     {"name": "Ray Example", "title": "CEO", "email": "ray@example.com", "verification": "VERIFIED", "hunter_confidence": 95}]


def test_hunter_people_hr_first_then_verified_and_research_started(store):
    org = run(store.create_org("Example Motors", "https://www.example.com", country="India"))
    started = []

    async def researcher(s, org_id, depth):
        started.append((org_id, depth))
    out = run(pf.run(store, hunter=hunter_with(P), researcher=researcher, today=date(2026, 12, 9)))
    names = [c["name"] for c in run(store.list_contacts(org_id=org["id"]))]
    assert sorted(names) == ["Lee Example", "Ray Example"]  # HR first, then the verified CEO
    assert out["added"] == 2 and out["verified"] == 1 and started == [(org["id"], "L1")]


def test_skips_orgs_with_contacts_closed_or_tried(store):
    a = run(store.create_org("Has Contact", "https://a.example.com"))
    run(store.create_contact(a["id"], "Pat Example", source="test"))
    run(store.create_org("No Site"))
    b = run(store.create_org("Client Org", "https://b.example.com"))
    run(store.set_relationship_status(b["id"], "EXISTING_CLIENT"))
    c = run(store.create_org("Open Org", "https://c.example.com"))
    h = hunter_with([])
    run(pf.run(store, hunter=h, researcher=lambda *a: None, today=date(2026, 12, 9)))
    assert h.calls == [c["id"]] and b
    run(pf.run(store, hunter=h, today=date(2026, 12, 20)))
    assert h.calls == [c["id"]]  # tried within 30 days
    run(pf.run(store, hunter=h, today=date(2027, 1, 20)))
    assert h.calls == [c["id"], c["id"]]


def test_brief_people_first_then_email_check(store):
    org = run(store.create_org("Brief Org", "https://www.example.com"))
    b = run(store.create_brief(org["id"], "L1"))
    run(store.finish_brief(b["id"], {"questions": {"decision_maker": {"people": [
        {"name": "Sam Example", "title": "Managing Director", "quote": "Sam Example, Managing Director",
         "source_url": "https://www.example.com/team"}]}}}))
    h = hunter_with(P)
    out = run(pf.run(store, hunter=h, finder=finder, today=date(2026, 12, 9)))
    contacts = {c["name"]: c for c in run(store.list_contacts(org_id=org["id"]))}
    assert contacts["Sam Example"]["email"] == "sam@example.com"
    assert contacts["Sam Example"]["verification_status"] == "VERIFIED"
    assert len(contacts) == 2 and "Lee Example" in contacts and out["verified"] == 1


def test_daily_once_and_switch(store):
    run(store.create_org("Open Org", "https://c.example.com"))
    h = hunter_with([], listed=4)
    assert run(pf.tick(store, None, today=date(2026, 12, 9), hunter=h))["orgs"] == 1
    assert run(pf.tick(store, None, today=date(2026, 12, 9), hunter=h)) is None
    run(pf.set_settings(store, enabled=False))
    assert run(pf.tick(store, None, today=date(2026, 12, 10), hunter=h)) is None
    with pytest.raises(ValueError):
        run(pf.set_settings(store, per_day=50))
    log = run(pf.status(store))["log"]
    assert "none in a decision-making role" in log[0]["results"][0]["notes"][0]


def test_one_failure_does_not_stop_the_rest(store):
    run(store.create_org("A Org", "https://a.example.com"))
    run(store.create_org("B Org", "https://b.example.com"))

    async def broken(org, env=None, state=None):
        raise RuntimeError("network down")
    out = run(pf.run(store, hunter=broken, today=date(2026, 12, 9)))
    assert out["orgs"] == 2 and all("network down" in r["notes"][0] for r in out["results"])


def test_role_order_and_skips(store):
    org = run(store.create_org("Role Org", "https://www.example.com"))
    people = [{"name": "Ann Example", "title": "Head of Legal", "email": "a@example.com", "verification": "VERIFIED"},
              {"name": "Ben Example", "title": "CEO", "email": "b@example.com", "verification": "VERIFIED"},
              {"name": "Cy Example", "title": "HR Director", "email": "c@example.com", "verification": "RISKY"}]
    run(pf.run(store, hunter=hunter_with(people), researcher=lambda *a: None, today=date(2026, 12, 9)))
    names = [c["name"] for c in run(store.list_contacts(org_id=org["id"]))]
    assert sorted(names) == ["Ben Example", "Cy Example"]


def test_second_run_refused_while_one_runs(store):
    assert run(pf._claim(store)) is True
    with pytest.raises(ValueError):
        run(pf.run(store, hunter=hunter_with([])))
    assert run(pf.tick(store, None, today=date(2026, 12, 9), hunter=hunter_with([]))) is None
    run(pf._release(store))
    assert run(pf._claim(store)) is True
