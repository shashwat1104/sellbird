"""Phase 1 step 1f: the Japan connection rule. Fictional data only."""

from yoisho_bd.japan import classify


def f(kind, label="FACT", source="S1"):
    return {"kind": kind, "label": label, "source": source if label != "UNKNOWN" else ""}


def test_levels():
    assert classify([])["level"] == "NONE_FOUND"
    assert classify([f("PARTNERS", "INFERENCE", "")])["level"] == "NONE_FOUND"   # industry guess, no source
    assert classify([f("PARTNERS", "UNKNOWN")])["level"] == "NONE_FOUND"
    assert classify([f("CLIENTS", "INFERENCE")])["level"] == "WEAK"
    assert classify([f("CLIENTS", "INFERENCE"), f("HIRING", "INFERENCE")])["level"] == "MODERATE"
    assert classify([f("HIRING")])["level"] == "MODERATE"
    assert classify([f("HIRING"), f("PRODUCTS")])["level"] == "STRONG"
    assert classify([f("OPERATIONS")])["level"] == "STRONG"
    assert classify([f("SUBSIDIARY"), f("HIRING", "INFERENCE")])["level"] == "VERIFIED"
    assert classify([f("LOCATED_IN_JAPAN")])["confidence"] == "high"


def test_same_evidence_same_level():
    items = [f("CLIENTS"), f("EXPANSION", "INFERENCE"), f("NOT_A_KIND")]
    assert classify(items) == classify(list(reversed(items))) or \
        classify(items)["level"] == classify(list(reversed(items)))["level"]
    assert classify(items)["level"] == "MODERATE"
