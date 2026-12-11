"""Risky (accept-all) addresses: allowed, within tight limits.

Large companies accept mail for every address at their domain, so no checker
confirms one person's mailbox. Yoisho emails such an address only when:

- the person works in HR, training, learning or talent (the buyers);
- the organization has research, as for any draft;
- the date has reached the policy's start (after warmup reaches full volume);
- fewer than `per_day` Risky emails went out today (default 1);
- no Risky email has bounced since you last turned this on.

The first Risky bounce stops every Risky email until you turn them back on
under Email health. Verified addresses are never affected.
"""

from __future__ import annotations

import json
from datetime import date

from yoisho_bd.store import Store

POLICY_KEY = "risky_policy"
EMAILS_KEY = "risky_emails"
DEFAULTS = {"enabled": True, "start": "2026-12-18", "per_day": 1, "stopped": ""}


def role_ok(contact: dict) -> bool:
    from yoisho_bd.peoplefinder import role_rank
    return role_rank(contact.get("job_title", "")) == 0


async def _get(store: Store, key: str, default):
    async with store.connect() as db:
        async with db.execute("SELECT value FROM yo_settings WHERE key=?", (key,)) as c:
            row = await c.fetchone()
    return json.loads(row[0]) if row else default


async def _put(store: Store, key: str, value) -> None:
    async with store.connect() as db:
        await db.execute("INSERT INTO yo_settings(key, value) VALUES(?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))
        await db.commit()


async def policy(store: Store) -> dict:
    return {**DEFAULTS, **await _get(store, POLICY_KEY, {})}


async def set_policy(store: Store, *, enabled=None, restart: bool = False) -> dict:
    p = await policy(store)
    if enabled is not None:
        p["enabled"] = bool(enabled)
    if restart:
        p["stopped"] = ""
    await _put(store, POLICY_KEY, p)
    return p


async def remember(store: Store, email: str) -> None:
    emails = await _get(store, EMAILS_KEY, [])
    email = email.strip().lower()
    if email not in emails:
        await _put(store, EMAILS_KEY, emails + [email])


async def hold_reason(store: Store, state, email: str, *, today: date | None = None) -> str:
    """Why a Risky email waits now, or "" when it goes."""
    today = today or date.today()
    p = await policy(store)
    if not p["enabled"]:
        return "Risky addresses are switched off"
    if p["stopped"]:
        return f"Risky addresses stopped: {p['stopped']}"
    if today.isoformat() < p["start"]:
        return f"Risky addresses start on {p['start']}"
    emails = set(await _get(store, EMAILS_KEY, []))
    import aiosqlite
    async with aiosqlite.connect(state.db_path) as db:
        async with db.execute("SELECT to_email FROM outbox WHERE status='sent' AND kind='sequence' "
                              "AND substr(sent_at,1,10)=?", (today.isoformat(),)) as c:
            sent = [r[0].strip().lower() for r in await c.fetchall()]
    if sum(1 for e in sent if e in emails) >= p["per_day"]:
        return f"Today's {p['per_day']} Risky email already went out"
    return ""


def send_rule_for(store_factory):
    async def rule(check):
        from sellbird.send_hooks import Hold
        if not check.cold or (check.prospect.email_status or "") != "risky":
            return None
        why = await hold_reason(await store_factory(), check.state, check.item["to_email"])
        return Hold(f"Yoisho: {why}") if why else None
    return rule


async def tick(store: Store, state) -> str:
    """Stop Risky sending after the first Risky bounce."""
    p = await policy(store)
    emails = await _get(store, EMAILS_KEY, [])
    if p["stopped"] or not emails:
        return ""
    for email in emails:
        if (await state.is_suppressed(email)) == "bounced":
            p["stopped"] = f"{email} bounced on {date.today().isoformat()}"
            await _put(store, POLICY_KEY, p)
            return p["stopped"]
    return ""


async def tick_step(ctx) -> None:
    from yoisho_bd import api
    await tick(await api.store(), ctx.state)
