"""The Yoisho work cycle (Phase 2, step 2a).

Sellbird's own heartbeat also finds prospects (Scout) and writes its own cold
emails (Writer). Yoisho finds organizations and drafts emails itself, so this
cycle runs only the two Sellbird parts Phase 2 reuses, in Sellbird's order:

1. Read replies (Handler): stop-on-reply, opt-outs, bounces.
2. Send what is due and approved (Sender): daily cap, send window, pause,
   bounce kill switch, pre-send gate. Only when every reply was read, so a
   follow-up never goes to someone who just answered.
3. Extension tick steps (Yoisho's own reply work, later steps).

It takes Sellbird's loop lock, so the dashboard's Engine screen sees it as the
running loop and never starts a second one. Run it as its own container
(docker-compose.override.yml, service ``engine``) so it survives restarts.
"""

from __future__ import annotations

import asyncio
import logging
import signal

logger = logging.getLogger("yoisho.engine")

# Zones set from the organization's country: Sellbird's own reading of Indian
# places is unreliable (AUDIT section 7), and both countries have one zone.
COUNTRY_ZONES = {
    "india": "Asia/Kolkata", "in": "Asia/Kolkata", "bharat": "Asia/Kolkata",
    "japan": "Asia/Tokyo", "jp": "Asia/Tokyo", "nippon": "Asia/Tokyo", "日本": "Asia/Tokyo",
}


def zone_for_country(country: str) -> str:
    """The time zone for an organization's country, or "" to leave it to Sellbird."""
    return COUNTRY_ZONES.get((country or "").strip().lower(), "")


async def cycle(config, state, brain, sender, handler) -> str:
    """One pass. Returns what happened, for the log."""
    from sellbird.extensions import run_tick_steps
    from sellbird.main import (
        in_quiet_hours, record_send_phase, send_hold_reason, sends_through_quiet_hours,
    )
    from sellbird.sending_mode import sync_sending_mode

    await sync_sending_mode(config, state)
    quiet = in_quiet_hours(config)
    send_only = quiet and sender.is_native and sends_through_quiet_hours(config)
    if quiet and not send_only:
        return "quiet hours"
    sender.cold_only = send_only
    if send_only and not await sender.cold_due_in_window():
        return "quiet hours, nothing due"
    problem = await brain.preflight()
    if problem:
        return f"paused: {problem}"
    max_calls = max(int(200 * (config.usage.max_daily_claude_percent / 100)), 1)
    if not await brain.is_within_budget(max_calls, max_percent=config.usage.max_daily_claude_percent):
        return "Claude usage limit reached"

    summary = await state.get_state_summary()
    open_convos = (summary.get("open_conversations", 0) + summary.get("auto_reply_handoffs", 0)) > 0
    read_ok = True
    if sender.is_native or open_convos:
        try:
            read_ok = (await asyncio.wait_for(handler.run(), timeout=600)) is True
        except Exception as e:
            logger.warning("Reading replies failed: %s", type(e).__name__)
            read_ok = False
    if sender.is_native:
        paused = brain.paused_reason
        if paused or not read_ok:
            held = send_hold_reason([] if read_ok else ["handle_replies"], paused,
                                    getattr(handler, "last_read_problem", ""))
            if held is not None:
                await record_send_phase(state, held)
        else:
            await record_send_phase(state, "")
            try:
                await asyncio.wait_for(sender.run(), timeout=600)
            except Exception as e:
                logger.warning("Sending failed: %s", type(e).__name__)
    await run_tick_steps(config, state)
    return "replies read and due emails handled" if read_ok else "replies not all read, nothing sent"


async def run_forever(stop: asyncio.Event) -> None:
    from sellbird.agents.handler import Handler
    from sellbird.agents.sender import Sender
    from sellbird.brain import Brain
    from sellbird.config import load_config, load_env
    from sellbird.state import StateManager

    from yoisho_bd import signature
    signature.install()
    config = load_config()
    env = load_env()
    state = StateManager()
    await state.init_db()
    brain = Brain(state, config.brain)
    sender = Sender(brain, state, config, env)
    handler = Handler(brain, state, config, env)
    interval = max(1, int(config.usage.heartbeat_interval_minutes)) * 60
    errors = 0
    logger.info("Yoisho engine online. Sellbird's prospect finder and writer stay off.")
    forwarder = asyncio.create_task(forward_forever(stop, config, env, state))
    while not stop.is_set():
        try:
            logger.info("Cycle: %s.", await cycle(config, state, brain, sender, handler))
            errors = 0
            wait = interval
        except asyncio.CancelledError:
            break
        except Exception as e:
            errors += 1
            wait = min(60 * 2 ** (errors - 1), 900)
            logger.error("Cycle failed (%d in a row): %s", errors, e, exc_info=True)
        try:
            await asyncio.wait_for(stop.wait(), timeout=wait)
        except asyncio.TimeoutError:
            pass
    forwarder.cancel()
    logger.info("Yoisho engine stopped.")


async def forward_forever(stop: asyncio.Event, config, env, state) -> None:
    """Step 2g: every 2 minutes, record new prospect replies and forward them.
    Its own loop, so forwarding never waits for the cycle or for any AI."""
    from sellbird.integrations.mail_provider import get_mail_provider, identity_from_config
    from yoisho_bd import api, replies

    provider = get_mail_provider(config, env)
    if provider is None or getattr(provider, "name", "") != "microsoft":
        logger.warning("Reply forwarding needs the Microsoft 365 mailbox. Not running.")
        return
    own = [identity_from_config(config).address]
    while not stop.is_set():
        try:
            report = await asyncio.wait_for(replies.fast_pass(await api.store(), state, provider, own), timeout=100)
            if any(report.values()):
                logger.info("Replies: %s", report)
        except Exception as e:
            logger.warning("Reply forwarding pass failed: %s", type(e).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=replies.FORWARD_EVERY_SECONDS)
        except asyncio.TimeoutError:
            pass


def configure(parser):
    """yoisho-engine: run the Yoisho work cycle until stopped."""
    def _main(args):
        import sys

        from sellbird.main import quiet_http_client_logs
        from sellbird.pidfile import (
            LOCK_FILE, hold_loop_lock, read_pid, release_loop_lock, remove_pid_file, write_pid_file,
        )

        logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
        quiet_http_client_logs()
        lock = hold_loop_lock(LOCK_FILE)
        if lock is None:
            print(f"A Sellbird loop is already running (pid {read_pid() or '?'}). Stop it first.")
            sys.exit(1)
        write_pid_file()

        async def go():
            stop = asyncio.Event()
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGTERM, signal.SIGINT):
                loop.add_signal_handler(sig, stop.set)
            await run_forever(stop)

        try:
            asyncio.run(go())
        finally:
            remove_pid_file()
            release_loop_lock(lock)
    return _main
