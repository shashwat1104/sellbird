"""Phase 1 step 1g: scoring. Fictional data only."""

import asyncio
from datetime import date

import pytest

from yoisho_bd import scoring
from yoisho_bd.store import Store
from yoisho_bd.tests.test_research import PAGES, FakeBrain, FakeReader, answer, do, make

AS_OF = date(2026, 11, 28)


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def store(tmp_path):
    s = Store(str(tmp_path / "bd.db"))
    run(s.init())
    return s


def brief(**content):
    return {"id": "BRF-000001", "content": content}


ORG = {"japan_connection": "VERIFIED", "learn_fit": "HIGH", "study_fit": "", "work_fit": "MEDIUM",
       "competitor_class": "GREEN", "relationship_status": "COLD_PROSPECT", "city": "Gurugram"}


def test_weights_and_maximum():
    assert sum(scoring.WEIGHTS.values()) == 100
    c = {"opportunities": [{"label": "FACT", "title": "a"}] * 4,
         "findings": [{"topic": "hiring", "label": "FACT", "claim": "x", "source": "S1", "source_date": "2026-10-01"}] * 3
                     + [{"topic": "partnerships", "label": "FACT", "claim": "p"}],
         "questions": {"decision_maker": {"role": "HR Head", "label": "FACT", "people": [{"name": "A"}]},
                       "relationship_role": {"value": "PARTNER"}}}
    contacts = [{"name": "A Example", "job_title": "HR", "email": "a@x.example.com", "verification_status": "VERIFIED"}]
    r = scoring.compute(dict(ORG, learn_fit="HIGH", work_fit="HIGH"), brief(**c), contacts, [], [{"occurred_on": "2026-11-01"}], AS_OF)
    assert r["total"] == 100 and r["priority"] == "P1"
    assert all(f["points"] <= f["max"] for f in r["factors"].values())


def test_priorities():
    assert scoring.priority_for(80) == "P1" and scoring.priority_for(79) == "P2"
    assert scoring.priority_for(60) == "P2" and scoring.priority_for(59) == "P3"
    assert scoring.priority_for(40) == "P3" and scoring.priority_for(39) == "MONITOR"
    assert scoring.priority_for(95, "RED") == "MONITOR"


def test_not_researched_scores_low_and_says_why():
    org = dict(ORG, japan_connection="NOT_ASSESSED", learn_fit="", work_fit="")
    r = scoring.compute(org, None, [], [], [], AS_OF)
    assert r["total"] == 0 and r["priority"] == "MONITOR"
    assert "Not researched yet" in r["explanation"]


def test_timing_counts_only_the_last_12_months():
    f = lambda d, label="FACT": {"topic": "expansion", "label": label, "claim": "x", "source": "S1", "source_date": d}
    r = scoring.compute(ORG, brief(findings=[f("2026-06-01"), f("2024-01-01"), f("2026-09-01", "INFERENCE"),
                                             f("")]), [], [], [], AS_OF)
    assert r["factors"]["timing"]["points"] == 5 + 3 + 2


def test_existing_partner_relationship_score_kept_apart():
    r = scoring.compute(dict(ORG, relationship_status="EXISTING_PARTNER"), None, [], [], [], AS_OF)
    assert r["relationship_score"] == 80
    assert r["factors"]["relationship"]["points"] == 2     # warm path only
    cold = scoring.compute(ORG, None, [], [], [], AS_OF)
    assert cold["relationship_score"] == 0


def test_same_evidence_same_score(store):
    org = make(store)
    run(do(store, org["id"]))                 # a brief scores the organization by itself
    first = run(store.latest_score(org["id"]))
    again = run(scoring.score_org(store, org["id"], as_of=date.fromisoformat(first["created_at"][:10])))
    assert (again["total"], again["priority"], again["factors"]) == (first["total"], first["priority"], first["factors"])
    assert again["inputs_hash"] == first["inputs_hash"]
    o = run(store.get_org(org["id"]))
    assert o["opportunity_score"] == first["total"] and o["priority"] == first["priority"]
    assert o["territory_tier"] is None or o["territory_tier"] >= 1


def test_score_changes_when_evidence_changes(store):
    org = make(store)
    run(do(store, org["id"]))
    before = run(store.latest_score(org["id"]))
    run(store.create_contact(org["id"], "Asha Example", source="met at an example event", job_title="Managing Director", email="asha@fictional-motors.example.com",
                             email_source="company website", verification_status="VERIFIED"))
    after = run(scoring.score_org(store, org["id"]))
    assert after["factors"]["access"]["points"] > before["factors"]["access"]["points"]
    assert after["inputs_hash"] != before["inputs_hash"]


def test_red_is_always_monitor(store):
    org = make(store)
    run(store.set_competitor_class(org["id"], "RED", reason="test competitor"))
    run(do(store, org["id"]))
    assert run(store.get_org(org["id"]))["priority"] == "MONITOR"


def test_rank_sort_uses_territory_for_near_ties(store):
    a = run(store.create_org("Alpha Example", "alpha.example.com", city="Ahmedabad"))
    b = run(store.create_org("Beta Example", "beta.example.com", city="Gurugram"))
    c = run(store.create_org("Gamma Example", "gamma.example.com"))
    for org, total in ((a, 62), (b, 60), (c, 75)):
        run(store.save_score(org["id"], total, scoring.priority_for(total), {}))
        run(scoring.score_org(store, org["id"]))       # sets territory tier
        run(store.save_score(org["id"], total, scoring.priority_for(total), {}))
    names = [o["name"] for o in run(store.list_orgs(sort="rank"))]
    assert names == ["Gamma Example", "Beta Example", "Alpha Example"]


def test_city_aliases():
    from yoisho_bd.presets import tier_of
    assert tier_of("Gurgaon") == tier_of("Gurugram") == 1
    assert tier_of("Bangalore") == 3 and tier_of("Lucknow") is None
