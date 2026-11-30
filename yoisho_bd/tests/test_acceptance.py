"""Phase 1 acceptance (brief section 8.17): the whole workflow through the
real API, then each of the 19 checks. Search and Claude are fakes; every
other part is the real code. Fictional data only.

    DISCOVER → RESEARCH → EVALUATE → SCORE → SAVE → CONTACT
    → CREATE OPPORTUNITY → CREATE TASK → VIEW ON DASHBOARD
"""

import time
from datetime import date

import pytest

from yoisho_bd import discovery, research
from yoisho_bd.tests.test_api import client  # noqa: F401  (fixture)
from yoisho_bd.tests.test_research import ABOUT, CAREERS, FakeBrain, FakeReader, answer

SITE = "https://fictional-motors.example.com"
PAGES = {SITE: """<html><head><title>Fictional Motors India</title></head><body>
<nav><a href="/about-us">About us</a> <a href="/careers">Careers</a></nav>
<p>Fictional Motors India Pvt Ltd is a wholly owned subsidiary of Fictional Motors Corporation, Tokyo.</p>
<p>We make brake systems for two-wheelers at our plant in Pune, Maharashtra.</p></body></html>""",
         SITE + "/about-us": ABOUT, SITE + "/careers": CAREERS}


class Search:
    async def search(self, client, phrase):
        return [{"url": SITE + "/", "title": "Fictional Motors India",
                 "snippet": "Japanese brake maker with a plant in Pune."},
                {"url": "https://en.wikipedia.org/wiki/Example", "title": "List of Japanese companies in India"}]


@pytest.fixture
def fakes(monkeypatch):
    monkeypatch.setattr(discovery, "TinyFishSearch", Search)
    real = research.research

    async def fake(store, brief_id, **kw):
        return await real(store, brief_id, brain=FakeBrain(answer()), reader=FakeReader(PAGES))

    monkeypatch.setattr(research, "research", fake)


def wait_brief(c, brief_id):
    for _ in range(100):
        b = c.get(f"/api/yoisho/briefs/{brief_id}").json()
        if b["status"] != "RUNNING":
            return b
        time.sleep(0.05)
    raise AssertionError("research did not finish")


def test_full_workflow(client, fakes):  # noqa: F811
    with client as c:
        api = lambda path: "/api/yoisho" + path   # noqa: E731
        # DISCOVER
        run = c.post(api("/discover"), json={"preset": "jp_companies_india", "cities": ["Pune"], "limit": 2}).json()
        assert run["status"] == "DONE" and run["new_count"] == 1
        hit = next(r for r in run["results"] if r["status"] == "NEW")
        assert next(r for r in run["results"] if r["status"] == "SOURCE")       # article kept apart
        # SAVE
        org = c.post(api(f"/discover/results/{hit['id']}/save"), json={}).json()
        assert org["website"].startswith(SITE)
        # RESEARCH, EVALUATE, SCORE
        brief = c.post(api(f"/orgs/{org['id']}/research"), json={"depth": "L1"}).json()
        brief = wait_brief(c, brief["id"])
        assert brief["status"] == "DONE"
        d = c.get(api(f"/orgs/{org['id']}")).json()
        assert d["org"]["research_status"] == "L1"
        assert d["org"]["japan_connection"] == "VERIFIED"                        # from a checked quote
        assert d["done_brief"]["content"]["opportunities"]                       # evaluated
        assert d["score"]["total"] > 0 and d["org"]["priority"] in ("P1", "P2", "P3", "MONITOR")
        facts = [e for e in d["evidence"] if e["label"] == "FACT"]
        assert facts and all(e["source_url"] and e["quote"] for e in facts)    # sources on every fact
        # CONTACT (the person the brief names, with its source)
        contact = c.post(api(f"/orgs/{org['id']}/contacts/from-brief"), json={"index": 0}).json()
        assert contact["source"].endswith("/about-us")
        # CREATE OPPORTUNITY
        opp = c.post(api("/opportunities"), json={"org_id": org["id"], "name": "Japanese for new engineers",
                                                 "pillar": "LEARN", "origin": f"research {brief['id']}"}).json()
        assert opp["id"].startswith("OPP-")
        # CREATE TASK
        task = c.post(api("/tasks"), json={"title": "Write to the HR head", "org_id": org["id"],
                                           "due_date": date.today().isoformat(), "priority": "HIGH"}).json()
        assert task["id"].startswith("TSK-")
        # VIEW ON DASHBOARD
        counts = c.get(api("/counts")).json()
        assert counts["organizations"] == 1 and counts["researched"] == 1
        assert counts["active_opportunities"] == 1 and counts["tasks_due"] == 1 and counts["contacts"] == 1
        nxt = c.get(api("/next-actions")).json()
        assert nxt["actions"][0]["title"] == "Write to the HR head"
        assert any(r["field"] == "research_status" for r in nxt["recent"])
        # the page itself loads with the Yoisho screens in it
        assert "yo.openOrg" in c.get("/static/app.js").text


def test_the_19_checks(client, fakes):  # noqa: F811
    with client as c:
        api = lambda path: "/api/yoisho" + path   # noqa: E731
        # 1 discovery, 7 saving
        run = c.post(api("/discover"), json={"preset": "jp_companies_india", "limit": 1}).json()
        org = c.post(api(f"/discover/results/{run['results'][0]['id']}/save"), json={}).json()
        # 8 duplicate prevention: the same save, a second search, a hand-made copy
        assert c.post(api(f"/discover/results/{run['results'][0]['id']}/save"), json={}).status_code == 400
        run2 = c.post(api("/discover"), json={"preset": "jp_companies_india", "limit": 1}).json()
        assert run2["results"][0]["status"] == "IN_CRM"
        dup = c.post(api("/orgs"), json={"name": "Other name", "website": SITE})
        assert dup.status_code == 409 and dup.json()["existing"]["id"] == org["id"]
        # 2 research, 3 source attribution, 4 Japan connection, 5 opportunity analysis, 6 scoring
        b = wait_brief(c, c.post(api(f"/orgs/{org['id']}/research"), json={"depth": "L1"}).json()["id"])
        content = b["content"]
        assert content["sources"] and all(s["url"] for s in content["sources"])
        assert content["japan_connection"]["level"] == "VERIFIED" and content["japan_connection"]["rule"]
        assert all(o["source"] for o in content["opportunities"])
        score = c.get(api(f"/orgs/{org['id']}")).json()["score"]
        assert set(score["factors"]) == {"japan", "relevance", "pillar", "timing", "access", "relationship"}
        again = c.post(api(f"/orgs/{org['id']}/score"), json={}).json()
        assert again["total"] == score["total"]                                 # same evidence, same score
        # 9 contact, 10 opportunity, 11 task creation
        con = c.post(api("/contacts"), json={"org_id": org["id"], "name": "Ben Example", "source": "example event",
                                            "job_title": "HR Head"})
        assert con.status_code == 200
        assert c.post(api("/contacts"), json={"org_id": org["id"], "name": "No Source"}).status_code == 400
        opp = c.post(api("/opportunities"), json={"org_id": org["id"], "name": "Pilot", "pillar": "LEARN"}).json()
        task = c.post(api("/tasks"), json={"title": "Call", "org_id": org["id"]}).json()
        # 12 editing records, with the reason kept
        c.patch(api(f"/orgs/{org['id']}"), json={"industry": "Auto parts", "_reason": "from the brief"})
        c.patch(api(f"/opportunities/{opp['id']}"), json={"stage": "QUALIFIED"})
        c.patch(api(f"/tasks/{task['id']}"), json={"status": "DONE"})
        hist = c.get(api(f"/orgs/{org['id']}")).json()["history"]
        assert any(h["field"] == "industry" and h["reason"] == "from the brief" for h in hist)
        # 13 archiving, and restoring
        assert c.post(api(f"/orgs/{org['id']}/archive"), json={"reason": "test"}).status_code == 200
        assert c.get(api("/orgs")).json()["items"] == []
        assert len(c.get(api("/orgs?archived=1")).json()["items"]) == 1
        c.post(api(f"/orgs/{org['id']}/restore"), json={})
        # 14 search across records
        found = c.get(api("/search?q=Fictional")).json()
        assert any(x.get("id") == org["id"] for group in found.values() for x in group)
        # 15 filtering
        assert len(c.get(api("/orgs?japan_connection=VERIFIED")).json()["items"]) == 1
        assert c.get(api("/orgs?japan_connection=NONE_FOUND")).json()["items"] == []
        # 16 dashboard metrics match the records
        counts = c.get(api("/counts")).json()
        assert counts["organizations"] == 1 and counts["contacts"] == 1 and counts["researched"] == 1
        # 17 loading states, 18 empty states: present in the screens
        js = c.get("/static/app.js").text
        assert "yo-spin" in js and "Searching…" in js
        assert "No organizations yet" in js and "No contacts yet" in js and "Nothing waiting" in js
        # 19 error handling: clear messages, right codes, never a crash
        assert c.get(api("/orgs/ORG-999999")).status_code == 404
        assert c.post(api("/orgs"), content="not json", headers={"Content-Type": "application/json"}).status_code == 400
        assert c.post(api(f"/orgs/{org['id']}/research"), json={"depth": "L9"}).json()["error"]
        assert c.post(api("/discover"), json={"preset": "nope"}).status_code == 400
