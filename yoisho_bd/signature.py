"""The founder's text signature under every Yoisho email (Phase 2).

Sellbird's own signature setting is a logo only (channels.email.signature);
the words come from the email text. This adds the text part: the file
private/signature.txt (never in git, it holds a phone number), appended to
each draft Yoisho writes, once. The logo follows under it when set.
"""

from __future__ import annotations

from pathlib import Path

from yoisho_bd.server import PROJECT

SIGNATURE_FILE = PROJECT / "private" / "signature.txt"
MAX_CHARS = 1000


def load(path: Path | None = None) -> str:
    path = path or SIGNATURE_FILE
    try:
        text = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    if len(text) > MAX_CHARS:
        raise ValueError(f"{path.name} is longer than {MAX_CHARS} characters.")
    return "\n".join(line.rstrip() for line in text.splitlines())


def add(body: str, signature: str | None = None) -> str:
    """The body with the signature under it, never twice."""
    signature = load() if signature is None else signature.strip()
    body = (body or "").rstrip()
    if not signature or body.endswith(signature):
        return body
    return f"{body}\n\n{signature}"
