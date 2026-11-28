"""Phase 1 step 1a: prove the three live services work on this server.

1. One web search through TinyFish.
2. One website read through Sellbird's checked HTTP client.
3. One Claude answer through Sellbird's Brain (no tools, plan quota).

Prints a pass or fail line for each, with counts only. Sends nothing, saves
nothing except the usage record Sellbird keeps for every Claude call.
"""

from __future__ import annotations

import asyncio
import re

DEFAULT_QUERY = "Japanese manufacturing company India subsidiary"


async def _search(query: str) -> tuple[bool, str, list]:
    import httpx

    from sellbird.collectors.discover import DiscoveryQuery, TinyFish
    from sellbird.config import load_env

    env = load_env().model_dump()
    if not str(env.get("tinyfish_api_key", "")).strip():
        return False, "TINYFISH_API_KEY is empty in .env", []
    async with httpx.AsyncClient(timeout=20) as client:
        results = await TinyFish().fetch(client, env, DiscoveryQuery(term=query, depth=10))
    with_site = [b for b in results if b.website or b.domain]
    if not with_site:
        return False, f"search answered with {len(results)} results, none with a website", []
    return True, f"{len(results)} results, {len(with_site)} with a website", with_site


async def _read(candidates: list) -> tuple[bool, str, str]:
    from sellbird.collectors.profile import _text
    from sellbird.public_http import public_http_client

    async with public_http_client(timeout=15) as client:
        for business in candidates[:5]:
            url = business.website or f"https://{business.domain}"
            try:
                resp = await client.get(url)
            except Exception:
                continue
            if resp.status_code != 200 or "html" not in resp.headers.get("content-type", ""):
                continue
            text = re.sub(r"\s+", " ", _text(resp.text)).strip()
            if len(text) >= 200:
                return True, f"read 1 page, {len(text)} characters of text", text
    return False, "none of the first 5 results gave a readable page", ""


async def _think(page_text: str) -> tuple[bool, str]:
    from sellbird.brain import Brain
    from sellbird.config import load_config
    from sellbird.state import StateManager

    state = StateManager()
    await state.init_db()
    brain = Brain(state, load_config().brain)
    prompt = (
        "Below is text from one company website. In one sentence, say what the "
        "company does. Use only the text. If the text does not say, answer UNKNOWN.\n\n"
        "<page>\n" + page_text[:4000] + "\n</page>"
    )
    answer = (await brain.think(prompt, agent="yoisho", task="livecheck")).strip()
    if not answer:
        reason = brain.paused_reason() or "Claude gave an empty answer"
        return False, reason
    return True, f"Claude answered ({len(answer.split())} words)"


async def run(query: str = DEFAULT_QUERY) -> int:
    """Run the three checks. Returns the number of failed checks."""
    failures = 0
    ok, note, candidates = await _search(query)
    print(f"[{'PASS' if ok else 'FAIL'}] 1. Web search (TinyFish): {note}")
    failures += not ok

    text = ""
    if ok:
        ok, note, text = await _read(candidates)
    else:
        note = "skipped, the search failed"
    print(f"[{'PASS' if ok else 'FAIL'}] 2. Website read: {note}")
    failures += not ok

    if text:
        ok, note = await _think(text)
    else:
        ok, note = False, "skipped, no page text to read"
    print(f"[{'PASS' if ok else 'FAIL'}] 3. Claude answer: {note}")
    failures += not ok

    print("All 3 live checks passed." if not failures else f"{failures} of 3 checks failed.")
    return failures


async def brief_check(name: str, website: str, depth: str) -> int:
    """Run one live research brief against a throwaway database and print
    counts only. Your CRM is never touched."""
    import tempfile

    from yoisho_bd import research
    from yoisho_bd.store import Store

    with tempfile.TemporaryDirectory() as tmp:
        store = Store(f"{tmp}/check.db")
        await store.init()
        org = await store.create_org(name, website)
        brief = await store.create_brief(org["id"], depth)
        b = await research.research(store, brief["id"])
        if b["status"] != "DONE":
            print(f"[FAIL] Brief {depth}: {b['error']}")
            return 1
        c = b["content"]
        items = [c["overview"], *c["findings"], *c["questions"].values(), *c["opportunities"]]
        labels = {k: sum(i.get("label") == k for i in items) for k in ("FACT", "INFERENCE", "UNKNOWN")}
        facts = [i for i in items if i.get("label") == "FACT"]
        sourced = sum(bool(i.get("source_url") and i.get("quote")) for i in facts)
        downgraded = sum(bool(i.get("note")) for i in items)
        kinds = {}
        for s in c["sources"]:
            kinds[s["kind"]] = kinds.get(s["kind"], 0) + 1
        print(f"[PASS] Brief {depth}: {b['pages_read']} pages read {kinds}")
        print(f"  claims: {labels['FACT']} verified facts, {labels['INFERENCE']} inferences, "
              f"{labels['UNKNOWN']} unknown")
        print(f"  facts with source link and quote: {sourced} of {len(facts)}")
        print(f"  claims corrected by the checker: {downgraded}")
        print(f"  japan connection: {c['japan_connection']['level']}, opportunities: {len(c['opportunities'])}, "
              f"named people kept: {len(c['questions']['decision_maker'].get('people', []))}")
        print(f"  nine questions answered: {sum(q['label'] != 'UNKNOWN' for q in c['questions'].values())} of 9")
        return 0 if sourced == len(facts) else 1


def configure(parser):
    parser.add_argument("--query", default=DEFAULT_QUERY, help="Search phrase for check 1")
    parser.add_argument("--brief", nargs=2, metavar=("NAME", "WEBSITE"),
                        help="Run one live research brief on a throwaway database")
    parser.add_argument("--depth", default="L1", choices=["L1", "L2"])

    def _main(args):
        if args.brief:
            raise SystemExit(asyncio.run(brief_check(args.brief[0], args.brief[1], args.depth)))
        raise SystemExit(1 if asyncio.run(run(args.query)) else 0)

    return _main
