"""Email health (Phase 2, step 2i).

One screen with the numbers the brief asks to watch: emails sent, replies,
bounces, opt-outs, complaints, and the forwarding log's problems, next to
the controls that keep sending safe: the global pause, today's cold-email
limit under the warmup ramp, and the domain's DNS checks.

DNS results are shown only as checked, with the time of the check, never as
a standing claim. Counts come straight from the databases: Sellbird's
Outbox and suppressions, and Yoisho's replies.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

from yoisho_bd.store import Store

PAUSE_KEY = "sending_paused"
DNS_KEY = "dns_check"


async def _rows(db_path: str, sql: str, params=()) -> list:
    import aiosqlite
    async with aiosqlite.connect(db_path) as db:
        async with db.execute(sql, params) as c:
            return await c.fetchall()


async def summary(store: Store, state, config, *, today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    week = (today - timedelta(days=6)).isoformat()
    db = state.db_path

    async def one(sql, params=()):
        return (await _rows(db, sql, params))[0][0] or 0

    sent_total = await one("SELECT COUNT(*) FROM outbox WHERE status='sent' AND kind='sequence'")
    sent_week = await one("SELECT COUNT(*) FROM outbox WHERE status='sent' AND kind='sequence' AND substr(sent_at,1,10)>=?", (week,))
    sent_today = await one("SELECT COUNT(*) FROM outbox WHERE status='sent' AND kind='sequence' AND substr(sent_at,1,10)=?",
                           (today.isoformat(),))
    replies_sent = await one("SELECT COUNT(*) FROM outbox WHERE status='sent' AND kind='reply'")
    queued = await one("SELECT COUNT(*) FROM outbox WHERE status='approved'")
    bounces = await one("SELECT COUNT(*) FROM suppressions WHERE reason='bounced'")
    opt_outs = await one("SELECT COUNT(*) FROM suppressions WHERE reason='opted_out'")
    complaint_blocks = await one("SELECT COUNT(*) FROM suppressions WHERE reason='complaint'")
    async with store.connect() as ydb:
        async def yone(sql):
            async with ydb.execute(sql) as c:
                return (await c.fetchone())[0] or 0
        replies_in = await yone("SELECT COUNT(*) FROM yo_replies")
        complaints = await yone("SELECT COUNT(*) FROM yo_replies WHERE category='Complaint'")
        forward_problems = await yone("SELECT COUNT(*) FROM yo_replies WHERE forward_status IN ('FAILED','CHECK','NOT_SET')")
        async with ydb.execute("SELECT value FROM yo_settings WHERE key=?", (DNS_KEY,)) as c:
            row = await c.fetchone()
    email = config.channels.email
    warmup = email.warmup
    first_cold = ""
    if warmup.start_date:
        first_cold = (date.fromisoformat(warmup.start_date) + timedelta(days=warmup.min_days)).isoformat()
    rate = round(100 * bounces / sent_total, 1) if sent_total else 0.0
    return {
        "paused": await state.get_setting(PAUSE_KEY) or "",
        "mailbox": getattr(config.persona, "email", "") or "",
        "cap_today": email.cold_daily_cap(today), "cap_max": email.max_daily_sends,
        "first_cold_day": first_cold,
        "sent": {"today": sent_today, "week": sent_week, "total": sent_total, "replies": replies_sent, "queued": queued},
        "replies_in": replies_in, "bounces": bounces, "bounce_rate": rate,
        "bounce_limit": round(100 * float(getattr(email, "max_bounce_rate", 0.05)), 1),
        "opt_outs": opt_outs, "complaints": complaints + complaint_blocks, "forward_problems": forward_problems,
        "dns": json.loads(row[0]) if row else None,
        "risky": await _risky(store),
    }


async def _risky(store: Store) -> dict:
    from yoisho_bd import risky
    return await risky.policy(store)


def _dns_checks(domain: str, dkim_selector: str) -> list[dict]:
    from sellbird import deliverability as d
    checks = [d.check_mx(domain), d.check_spf(domain), d.check_dkim(domain, dkim_selector), d.check_dmarc(domain),
              d.check_domain_age(domain), *d.check_domain_blocklists(domain)]
    return [{"name": c.name, "status": c.status, "detail": c.detail} for c in checks]


async def run_dns(store: Store, domain: str, *, dkim_selector: str = "selector1", checker=None) -> dict:
    domain = (domain or "").strip().lower()
    if not domain or "." not in domain:
        raise ValueError("No sending domain set (persona.email).")
    checks = await asyncio.to_thread(checker or _dns_checks, domain, dkim_selector)
    result = {"domain": domain, "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "checks": checks}
    async with store.connect() as db:
        await db.execute("INSERT INTO yo_settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (DNS_KEY, json.dumps(result)))
        await db.commit()
    return result


async def pause(state, reason: str = "paused from Email health") -> None:
    await state.set_setting(PAUSE_KEY, reason)


async def resume(state, confirm: str) -> None:
    if (confirm or "").strip().lower() != "resume":
        raise ValueError("Type resume to confirm.")
    await state.set_setting(PAUSE_KEY, "")
