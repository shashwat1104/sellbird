"""Website suggestions. Fictional data only."""

import asyncio

import pytest

from yoisho_bd import websites
from yoisho_bd.store import DuplicateOrganization, Store


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def store(tmp_path):
    s = Store(str(tmp_path / "bd.db"))
    run(s.init())
    return s


class Search:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    async def search(self, client, q):
        self.asked.append(q)
        for key, items in self.answers.items():
            if key in q:
                return items
        return []


def test_name_in_domain():
    assert websites.name_in_domain("Fictional Motors India", "fictional-motors.example.com")
    assert websites.name_in_domain("Fujitsu India / Fujitsu GDC", "global.fujitsu")
    assert not websites.name_in_domain("Fictional Motors", "carnews.example.com")


def test_find_accept_and_reject(store):
    a = run(store.create_org("Fictional Motors India", country="India"))
    b = run(store.create_org("Sample Trading", country="Japan"))
    c = run(store.create_org("Nobody Example", country="India"))
    search = Search({
        "Fictional Motors": [{"url": "https://en.wikipedia.org/wiki/X", "title": "Fictional Motors - Wikipedia"},
                             {"url": "javascript:alert(1)", "title": "x"},
                             {"url": "https://www.fictional-motors.example.com/in/", "title": "Fictional Motors India"}],
        "Sample Trading": [{"url": "https://othername.example.org/", "title": "Some trading house"}],
    })
    assert run(websites.run(store, searcher=search)) == 3
    assert "India official website" in search.asked[0]
    p = {x["org_name"]: x for x in run(websites.pending(store))}
    assert set(p) == {"Fictional Motors India", "Sample Trading"}           # nothing found for c
    assert p["Fictional Motors India"]["name_match"] == 1 and p["Sample Trading"]["name_match"] == 0
    r = run(websites.accept_name_matches(store))
    assert r["accepted"] == 1
    assert run(store.get_org(a["id"]))["website"] == "https://www.fictional-motors.example.com/in/"
    assert run(store.get_org(b["id"]))["website"] == ""                       # not a name match: you decide
    run(websites.reject(store, p["Sample Trading"]["id"]))
    assert run(websites.pending(store)) == []
    assert run(websites.missing(store)) == []                                 # nothing asked twice
    assert run(store.get_org(c["id"]))["website"] == ""


def test_accept_refuses_a_duplicate_site(store):
    run(store.create_org("Fictional Motors", "fictional-motors.example.com", country="India"))
    run(store.create_org("FM Group India", country="India"))
    run(websites.run(store, searcher=Search({"FM Group": [{"url": "https://fictional-motors.example.com/",
                                                          "title": "FM"}]})))
    s = run(websites.pending(store))[0]
    with pytest.raises(DuplicateOrganization):
        run(websites.accept(store, s["id"]))
