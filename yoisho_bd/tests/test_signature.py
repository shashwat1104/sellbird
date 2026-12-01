"""The text signature under Yoisho emails. Fictional details only."""

import pytest

from yoisho_bd import signature

SIG = "Regards,\nAlex Example\n\nE: alex@example.com"


def test_added_once():
    once = signature.add("Hello there.", SIG)
    assert once == "Hello there.\n\n" + SIG
    assert signature.add(once, SIG) == once


def test_none_set_leaves_body(tmp_path):
    assert signature.load(tmp_path / "missing.txt") == ""
    assert signature.add("Hi.  ", "") == "Hi."


def test_load_trims_and_caps(tmp_path):
    f = tmp_path / "signature.txt"
    f.write_text("\n" + SIG.replace("\n", "   \n") + "\n\n", encoding="utf-8")
    assert signature.load(f) == SIG
    f.write_text("x" * 1001, encoding="utf-8")
    with pytest.raises(ValueError):
        signature.load(f)
