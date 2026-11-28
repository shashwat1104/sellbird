"""Phase 1 step 1f: the Japan connection level, worked out in code.

Claude collects evidence. This file decides the level from checked
evidence only, with one fixed rule, so the same evidence always gives the
same level:

    VERIFIED    a verified fact of a direct link: Japanese parent,
                subsidiary or owner, or based in Japan
    STRONG      a verified fact of real business with Japan (operations,
                investors, partners, projects, contracts, expansion), or
                two verified facts of any kind
    MODERATE    one verified fact of a supporting link (Japanese clients,
                suppliers, hiring, language requirements, products,
                other activity), or two sourced inferences
    WEAK        one sourced inference
    NONE_FOUND  nothing with a source

Industry alone is never evidence (brief section 8.4): an inference with no
source counts for nothing.
"""

from __future__ import annotations

from yoisho_bd.offers import DIRECT_LINKS, JAPAN_LINKS, STRONG_LINKS


def classify(items: list[dict]) -> dict:
    facts = [i for i in items if i.get("label") == "FACT" and i.get("kind") in JAPAN_LINKS]
    sourced = [i for i in items if i.get("label") == "INFERENCE" and i.get("source")
               and i.get("kind") in JAPAN_LINKS]
    names = lambda xs: ", ".join(dict.fromkeys(JAPAN_LINKS[x["kind"]] for x in xs))
    direct = [f for f in facts if f["kind"] in DIRECT_LINKS]
    strong = [f for f in facts if f["kind"] in STRONG_LINKS]
    if direct:
        return {"level": "VERIFIED", "confidence": "high",
                "rule": f"Verified direct link: {names(direct)}."}
    if strong or len(facts) >= 2:
        basis = strong or facts
        return {"level": "STRONG", "confidence": "high",
                "rule": f"Verified business with Japan: {names(basis)}."}
    if facts:
        return {"level": "MODERATE", "confidence": "medium",
                "rule": f"One verified supporting link: {names(facts)}."}
    if len(sourced) >= 2:
        return {"level": "MODERATE", "confidence": "low",
                "rule": f"Two or more sourced inferences: {names(sourced)}. No verified fact yet."}
    if sourced:
        return {"level": "WEAK", "confidence": "low",
                "rule": f"One sourced inference: {names(sourced)}. No verified fact."}
    return {"level": "NONE_FOUND", "confidence": "medium" if items is not None else "low",
            "rule": "No Japan link with a source was found in the pages read."}
