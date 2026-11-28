"""Phase 1 step 1h: contacts. Fictional data only."""

import asyncio
from types import SimpleNamespace

import pytest

from yoisho_bd import contacts
from yoisho_bd.store import Store
from yoisho_bd.tests.test_research import do, make


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def store(tmp_path):
    s = Store(str(tmp_path / "bd.db"))
    run(s.init())
    return s


def test_split_name():
    assert contacts.split_name("Asha Example") == ("Asha", "Example")
    assert contacts.split_name("Dr. Asha K. Example") == ("Asha", "Example")
    assert contacts.split_name("Asha") == ("Asha", "")


def test_from_brief_uses_the_checked_person(store):
    org = make(store)
    run(do(store, org["id"]))
    c = run(contacts.from_brief(store, org["id"], 0))
    assert c["name"] == "Asha Example" and c["job_title"] == "Managing Director"
    assert c["source"].endswith("/about-us") and c["email"] == ""
    with pytest.raises(ValueError):
        run(contacts.from_brief(store, org["id"], 0))      # no duplicate
    with pytest.raises(LookupError):
        run(contacts.from_brief(store, org["id"], 5))


def test_hunter_people_keeps_decision_makers(store, monkeypatch):
    from sellbird.integrations import email_finder as ef

    async def fake(domain, key, limit=10):
        return [{"first_name": "Asha", "last_name": "Example", "position": "Head of HR", "value": "asha@x.example.com",
                 "verification": {"status": "valid"}},
                {"first_name": "Ben", "last_name": "Example", "position": "Sales Executive", "value": "ben@x.example.com"},
                {"first_name": "", "last_name": "", "position": "CEO", "value": "info@x.example.com"}]

    monkeypatch.setattr(ef, "hunter_domain_people", fake)
    env = SimpleNamespace(hunter_api_key="test-key-not-real")
    r = run(contacts.hunter_people({"domain": "x.example.com"}, env=env))
    assert [p["name"] for p in r["people"]] == ["Asha Example"] and r["people"][0]["verification"] == "VERIFIED"
    with pytest.raises(ValueError):
        run(contacts.hunter_people({"domain": "x.example.com"}, env=SimpleNamespace(hunter_api_key="")))
    with pytest.raises(ValueError):
        run(contacts.hunter_people({"domain": ""}, env=env))
    org = run(store.create_org("X Example", "x.example.com"))
    c = run(contacts.add_from_hunter(store, org["id"], r["people"][0]))
    assert c["email_source"] == "Hunter domain search" and c["verification_status"] == "VERIFIED"
    assert c["source"] == "Hunter domain search"


def test_find_email_labels_honestly(store):
    org = run(store.create_org("Y Example", "y.example.com"))
    c = run(store.create_contact(org["id"], "Asha Example", source="example event"))

    async def guess(first, last, domain, **kw):
        return SimpleNamespace(email="asha.example@y.example.com", status="guess", pattern="{first}.{last}")

    r = run(contacts.find_email(store, c["id"], finder=guess, env=SimpleNamespace()))
    assert r["found"] and r["contact"]["verification_status"] == "GUESS"
    assert "pattern" in r["contact"]["email_source"]
    with pytest.raises(ValueError):
        run(contacts.find_email(store, c["id"], finder=guess, env=SimpleNamespace()))

    c2 = run(store.create_contact(org["id"], "Ben Example", source="example event"))

    async def none(first, last, domain, **kw):
        return SimpleNamespace(email="", status="guess", pattern="")

    r = run(contacts.find_email(store, c2["id"], finder=none, env=SimpleNamespace()))
    assert not r["found"] and r["contact"]["email"] == ""
    c3 = run(store.create_contact(org["id"], "Chie", source="example event"))
    with pytest.raises(ValueError):
        run(contacts.find_email(store, c3["id"], finder=guess, env=SimpleNamespace()))
