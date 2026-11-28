"""Phase 1 step 1d: discovery presets. Fictional data only (public repo)."""

import asyncio

import pytest

from yoisho_bd import discovery, presets
from yoisho_bd.store import Store


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def store(tmp_path):
    s = Store(str(tmp_path / "bd.db"))
    run(s.init())
    return s


class FakeSearch:
    """Returns the same fictional items for every phrase."""

    def __init__(self, items, fail_after=None):
        self.items, self.fail_after, self.calls = items, fail_after, []

    async def search(self, client, phrase):
        if self.fail_after is not None and len(self.calls) >= self.fail_after:
            raise RuntimeError("TinyFish rate limit reached")
        self.calls.append(phrase)
        return self.items


ITEMS = [
    {"url": "https://www.fictional-motors.example.com/", "title": "Fictional Motors India",
     "snippet": "Japanese automotive parts maker with a plant in Pune."},
    {"url": "https://en.wikipedia.org/wiki/Example", "title": "List of Japanese companies"},
    {"url": "https://sample-nihongo.example.in/", "title": "Sample Nihongo Academy",
     "description": "Japanese language classes and JLPT coaching in Delhi."},
    {"url": "https://partner-co.example.com/", "title": "Partner Co"},
    {"url": "https://cold-co.example.com/about", "title": "Cold Co"},
    {"url": "https://fictional-motors.example.com/careers", "title": "Careers"},  # same domain
    {"url": "", "title": "no url"},
]


async def seed(store):
    partner = await store.create_org("Partner Co", "https://partner-co.example.com")
    await store.set_relationship_status(partner["id"], "EXISTING_PARTNER")
    cold = await store.create_org("Cold Co", "https://cold-co.example.com")
    return partner, cold


def by_domain(r):
    return {x["domain"]: x for x in r["results"]}


# ── presets ──

def test_fifteen_presets_in_priority_order():
    keys = [p.key for p in presets.ordered()]
    assert len(keys) == 15 == len(set(keys))
    groups = [p.group for p in presets.ordered()]
    assert groups == sorted(groups, key=lambda g: (g == 0, g))


def test_phrases_put_cities_first_and_dedupe():
    p = presets.PRESETS["jp_companies_india"]
    phrases = p.phrases(["Pune"], "engineers", 10)
    assert "Pune" in phrases[0] and "engineers" in phrases[0]
    assert len(phrases) == len(set(phrases))
    assert len(p.phrases(limit=2)) == 2


def test_city_tiers():
    assert presets.tier_of("Gurugram") < presets.tier_of("Ahmedabad")


# ── classifying ──

def test_classify_source():
    assert discovery.classify_source("en.wikipedia.org", "Anything")
    assert discovery.classify_source("example.com", "Top 10 Japanese firms")
    assert discovery.classify_source("fictional.example.com", "Fictional Ltd") == ""


def test_r1_only_for_training_institutes_in_india():
    jp = presets.PRESETS["jp_language_schools"]
    india = presets.PRESETS["jp_companies_india"]
    assert discovery.looks_r1(india, "x.example.in", "Learn Japanese in Delhi", "")
    assert discovery.looks_r1(jp, "school.example.jp", "Japanese language school Tokyo", "") == ""
    assert discovery.looks_r1(india, "uni.example.in", "University Japanese course", "") == ""
    assert discovery.looks_r1(india, "motors.example.com", "Fictional Motors", "car parts") == ""


# ── runs ──

def test_run_sorts_hits(store):
    partner, cold = run(seed(store))
    fake = FakeSearch(ITEMS)
    r = run(discovery.run_preset(store, "jp_companies_india", cities=["Pune"], limit=2, searcher=fake))
    assert r["status"] == "DONE" and r["searches"] == 2 and len(fake.calls) == 2
    d = by_domain(r)
    assert set(d) == {"fictional-motors.example.com", "en.wikipedia.org", "sample-nihongo.example.in",
                      "partner-co.example.com", "cold-co.example.com"}  # deduped, empty url skipped
    assert d["fictional-motors.example.com"]["status"] == "NEW"
    assert d["fictional-motors.example.com"]["snippet"].startswith("Japanese automotive")
    assert d["en.wikipedia.org"]["status"] == "SOURCE"
    assert d["sample-nihongo.example.in"]["status"] == "R1_LIKELY"
    assert d["partner-co.example.com"]["status"] == "KNOWN"
    assert d["partner-co.example.com"]["org_id"] == partner["id"]
    assert d["cold-co.example.com"]["status"] == "IN_CRM"
    assert r["found"] == 5 and r["new_count"] == 2
    assert r["results"][0]["status"] == "NEW"  # new first


def test_run_keeps_results_when_search_fails(store):
    r = run(discovery.run_preset(store, "jp_companies_india", limit=3,
                                 searcher=FakeSearch(ITEMS[:1], fail_after=1)))
    assert r["status"] == "PARTIAL" and r["searches"] == 1 and "rate limit" in r["error"]
    assert len(r["results"]) == 1
    r2 = run(discovery.run_preset(store, "jp_companies_india", limit=3,
                                  searcher=FakeSearch(ITEMS, fail_after=0)))
    assert r2["status"] == "FAILED" and r2["results"] == []
    runs = run(discovery.list_runs(store))
    assert [x["id"] for x in runs][:2] == [r2["id"], r["id"]]


def test_unknown_preset(store):
    with pytest.raises(ValueError):
        run(discovery.run_preset(store, "nope", searcher=FakeSearch([])))


# ── saving ──

def test_save_new_creates_bare_org_with_evidence(store):
    run(seed(store))
    r = run(discovery.run_preset(store, "jp_companies_india", limit=1, searcher=FakeSearch(ITEMS)))
    hit = by_domain(r)["fictional-motors.example.com"]
    org = run(discovery.save_result(store, hit["id"]))
    assert org["website"].startswith("https://www.fictional-motors")
    assert org["city"] in ("", None) and org["country"] in ("", None)
    assert org["competitor_class"] != "RED"
    ev = run(store.list_evidence(org["id"]))
    assert len(ev) == 1 and ev[0]["label"] == "INFERENCE" and ev[0]["source_url"] == hit["url"]
    again = run(discovery.get_run(store, r["id"]))
    assert by_domain(again)["fictional-motors.example.com"]["decided"] == "SAVED"
    with pytest.raises(ValueError):
        run(discovery.save_result(store, hit["id"]))
    # the next run sees it as already in the CRM
    r2 = run(discovery.run_preset(store, "jp_companies_india", limit=1, searcher=FakeSearch(ITEMS)))
    assert by_domain(r2)["fictional-motors.example.com"]["status"] == "IN_CRM"


def test_save_r1_sets_red_by_rule(store):
    r = run(discovery.run_preset(store, "jp_companies_india", limit=1, searcher=FakeSearch(ITEMS)))
    org = run(discovery.save_result(store, by_domain(r)["sample-nihongo.example.in"]["id"]))
    assert org["competitor_class"] == "RED"
    hist = run(store.history(org["id"]))
    assert any(h.get("actor") == "rule:R1" for h in hist)


def test_save_refuses_known_crm_and_sources(store):
    run(seed(store))
    r = run(discovery.run_preset(store, "jp_companies_india", limit=1, searcher=FakeSearch(ITEMS)))
    d = by_domain(r)
    for dom in ("partner-co.example.com", "cold-co.example.com", "en.wikipedia.org"):
        with pytest.raises(ValueError):
            run(discovery.save_result(store, d[dom]["id"]))


def test_dismiss(store):
    r = run(discovery.run_preset(store, "jp_companies_india", limit=1, searcher=FakeSearch(ITEMS)))
    res = run(discovery.dismiss_result(store, by_domain(r)["fictional-motors.example.com"]["id"]))
    assert res["decided"] == "DISMISSED"


def test_only_web_links_are_kept(store):
    bad = [{"url": "javascript://evil.example.com/%0aalert(1)", "title": "Evil Example"},
           {"url": "data:text/html,hi", "title": "Data Example"},
           {"url": "https://good.example.com/", "title": "Good Example"}]
    r = run(discovery.run_preset(store, "jp_companies_india", limit=1, searcher=FakeSearch(bad)))
    assert [x["url"] for x in r["results"]] == ["https://good.example.com/"]
    assert discovery.web_url(" https://a.example.com ") == "https://a.example.com"
    assert discovery.web_url("ftp://a.example.com") == ""
