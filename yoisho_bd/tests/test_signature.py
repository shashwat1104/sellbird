"""The signature under Yoisho emails. Fictional details only."""

import pytest

from yoisho_bd import signature

SRC = ("Regards,\nAlex Example\n{logo}\n[Learn more](https://example.com/) about Example Co\n\n"
       "E: alex@example.com")
PLAIN = "Regards,\nAlex Example\nLearn more (https://example.com/) about Example Co\n\nE: alex@example.com"


class Sig:
    content_id = "logo1"
    width, height = 150, 34
    alt = "Example Co"
    link = "https://example.com/"


def test_plain_form():
    assert signature.plain(SRC) == PLAIN


def test_added_once():
    once = signature.add("Hello there.", PLAIN)
    assert once == "Hello there.\n\n" + PLAIN
    assert signature.add(once, PLAIN) == once


def test_none_set_leaves_body(tmp_path):
    assert signature.load(tmp_path / "missing.txt") == ""
    assert signature.add("Hi.  ", "") == "Hi."


def test_load_trims_and_caps(tmp_path):
    f = tmp_path / "signature.txt"
    f.write_text("\n" + SRC.replace("\n", "   \n") + "\n\n", encoding="utf-8")
    assert signature.source(f) == SRC
    f.write_text("x" * 1001, encoding="utf-8")
    with pytest.raises(ValueError):
        signature.load(f)


def test_html_logo_after_name_and_link_on_words():
    out = signature.render("Hi Sam,\n\nA short note.\n\n" + PLAIN, Sig(), src=SRC,
                           fallback=lambda b, s: "FALLBACK")
    name, logo, link = out.index("Alex Example"), out.index('src="cid:logo1"'), out.index("Learn more")
    assert name < logo < link
    assert '<a href="https://example.com/">Learn more</a> about Example Co' in out
    assert "(https://example.com/)" not in out
    assert out.index("A short note.") < name


def test_html_escapes_text():
    src = "Regards,\n<b>Alex</b> & Co\n{logo}"
    out = signature.render("Hi.\n\n" + signature.plain(src), Sig(), src=src, fallback=None)
    assert "&lt;b&gt;Alex&lt;/b&gt; &amp; Co" in out and "<b>" not in out


def test_only_https_links_become_links():
    src = "[click](javascript:alert(1))\n[ok](https://example.com/)"
    out = signature.signature_html(src, None)
    assert "javascript:" not in out.replace("[click](javascript:alert(1))", "")
    assert '<a href="https://example.com/">ok</a>' in out


def test_other_email_uses_sellbird_renderer():
    out = signature.render("A reply Sellbird drafted.\n\nAlex", Sig(), src=SRC,
                           fallback=lambda b, s: "FALLBACK")
    assert out == "FALLBACK"


def test_install_replaces_both_renderers():
    from sellbird.integrations import microsoft
    from sellbird.integrations import signature as sb
    signature.install()
    signature.install()
    assert sb.render_html is signature.render and microsoft.render_html is signature.render
    assert signature._SELLBIRD_RENDER is not signature.render
