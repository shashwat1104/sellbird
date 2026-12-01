"""The founder's signature under every Yoisho email (Phase 2).

Sellbird's own signature setting is a logo placed after all the text
(channels.email.signature); links show as bare addresses. Yoisho's signature
is a small file, private/signature.txt (never in git, it holds a phone
number), written like this:

    Regards,
    Alex Example
    {logo}
    [Learn more](https://example.com/) about Example

    E: alex@example.com

- ``{logo}`` on its own line: where the logo goes.
- ``[words](https://...)``: those words become the link.

Each email carries the plain-text form (what the pre-send gate checks and
what text-only mail apps show): the logo line dropped, a link written as
"words (address)". The HTML form (``render``) shows the logo in place and
the words as the link. Sellbird's renderer is replaced by ``render`` at
install (plugin.py); an email that does not end with this signature, such as
one Sellbird drafts itself, goes through Sellbird's own renderer unchanged.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from yoisho_bd.server import PROJECT

SIGNATURE_FILE = PROJECT / "private" / "signature.txt"
MAX_CHARS = 1000
LOGO = "{logo}"
LINK = re.compile(r"\[([^\]\n]{1,80})\]\((https://[^\s()<>\"]{1,300})\)")


def source(path: Path | None = None) -> str:
    """The signature file as written, or "" when there is none."""
    path = path or SIGNATURE_FILE
    try:
        text = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    if len(text) > MAX_CHARS:
        raise ValueError(f"{path.name} is longer than {MAX_CHARS} characters.")
    return "\n".join(line.rstrip() for line in text.splitlines())


def plain(src: str) -> str:
    """The text form: no logo line, links as "words (address)"."""
    lines = [line for line in src.splitlines() if line.strip() != LOGO]
    return LINK.sub(lambda m: f"{m.group(1)} ({m.group(2)})", "\n".join(lines)).strip()


def load(path: Path | None = None) -> str:
    return plain(source(path))


def add(body: str, signature: str | None = None) -> str:
    """The body with the plain signature under it, never twice."""
    signature = load() if signature is None else signature.strip()
    body = (body or "").rstrip()
    if not signature or body.endswith(signature):
        return body
    return f"{body}\n\n{signature}"


def _logo_html(sig) -> str:
    img = (f'<img src="cid:{sig.content_id}" width="{sig.width}" height="{sig.height}" '
           f'alt="{html.escape(sig.alt)}" style="display:block;border:0;width:{sig.width}px;height:auto">')
    if sig.link:
        img = f'<a href="{html.escape(sig.link)}">{img}</a>'
    return f'<div style="margin:0.6em 0">{img}</div>'


def signature_html(src: str, sig) -> str:
    blocks, lines = [], []

    def flush():
        if lines:
            blocks.append('<p style="margin:0 0 1em 0">' + "<br>\n".join(lines) + "</p>")
            lines.clear()

    for line in src.splitlines():
        if line.strip() == LOGO:
            flush()
            if sig is not None:
                blocks.append(_logo_html(sig))
        elif not line.strip():
            flush()
        else:
            out, pos = [], 0
            for m in LINK.finditer(line):
                out.append(html.escape(line[pos:m.start()]))
                out.append(f'<a href="{html.escape(m.group(2))}">{html.escape(m.group(1))}</a>')
                pos = m.end()
            out.append(html.escape(line[pos:]))
            lines.append("".join(out))
    flush()
    return "\n".join(blocks)


def render(body: str, sig, *, src: str | None = None, fallback=None) -> str:
    """HTML for one email: Sellbird's paragraphs for the message, then the
    signature with the logo and links in place."""
    from sellbird.integrations import signature as sb

    fallback = fallback or _SELLBIRD_RENDER or sb.render_html
    src = source() if src is None else src
    text = plain(src) if src else ""
    body = (body or "").replace("\r\n", "\n").rstrip()
    if not text or not body.endswith(text):
        return fallback(body, sig)
    message = body[: -len(text)].rstrip()
    paragraphs = [p for p in re.split(r"\n[ \t]*\n", message) if p.strip()]
    parts = [f'<p style="margin:0 0 1em 0">{sb._paragraph(p)}</p>' for p in paragraphs]
    parts.append(signature_html(src, sig))
    return (
        '<!DOCTYPE html>\n<html><head><meta charset="utf-8"></head><body>\n'
        '<div dir="auto">\n<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5">\n'
        + "\n".join(parts)
        + "\n</div>\n</div>\n</body></html>\n"
    )


_SELLBIRD_RENDER = None


def install() -> None:
    """Use ``render`` wherever Sellbird builds an email's HTML. Once."""
    global _SELLBIRD_RENDER
    from sellbird.integrations import microsoft, signature as sb

    if _SELLBIRD_RENDER is None:
        _SELLBIRD_RENDER = sb.render_html
    sb.render_html = render
    microsoft.render_html = render
