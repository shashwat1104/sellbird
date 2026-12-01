"""Phase 2 step 2i: Email health. Fictional data, no network."""

import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from yoisho_bd import health
from yoisho_bd.store import Store


def run(coro):
    return asyncio.run(coro)


class Email:
    max_daily_sends = 5
    max_bounce_rate = 0.05
    warmup = SimpleNamespace(start_date="2026-12-01", min_days=14)

    def cold_daily_cap(self, today=None):
        return 0 if today < date(2026, 12, 15) else 2


CONFIG = SimpleNamespace(channels=SimpleNamespace(email=Email()), persona=SimpleNamespace(email="hello@example.com"))


@pytest.fixture
def world(tmp_path):
    from sellbird.state import StateManager
    s = Store(str(tmp_path / "bd.db"))
    run(s.init())
    st = StateManager(str(tmp_path / "sellbird.db"))
    run(st.init_db())
    return s, st


def test_empty_counts_and_warmup(world):
    s, st = world
    h = run(health.summary(s, st, CONFIG, today=date(2026, 12, 2)))
    assert h["cap_today"] == 0 and h["first_cold_day"] == "2026-12-15"
    assert h["sent"]["total"] == 0 and h["bounce_rate"] == 0.0 and h["bounce_limit"] == 5.0
    assert h["paused"] == "" and h["dns"] is None and h["mailbox"] == "hello@example.com"


def test_counts_bounces_opt_outs_and_complaints(world):
    s, st = world
    run(st.add_suppression("address", "a@example.com", "bounced"))
    run(st.add_suppression("address", "b@example.com", "opted_out"))
    run(st.add_suppression("address", "c@example.com", "complaint"))
    h = run(health.summary(s, st, CONFIG, today=date(2026, 12, 16)))
    assert (h["bounces"], h["opt_outs"], h["complaints"], h["cap_today"]) == (1, 1, 1, 2)


def test_pause_and_resume_needs_the_word(world):
    s, st = world
    run(health.pause(st))
    assert run(health.summary(s, st, CONFIG, today=date(2026, 12, 2)))["paused"]
    with pytest.raises(ValueError):
        run(health.resume(st, "yes"))
    assert run(st.get_setting("sending_paused"))
    run(health.resume(st, " Resume "))
    assert not run(st.get_setting("sending_paused"))


def test_dns_check_is_stored_with_its_time(world):
    s, st = world
    seen = []

    def checker(domain, selector):
        seen.append((domain, selector))
        return [{"name": "SPF", "status": "ok", "detail": "found"}]
    out = run(health.run_dns(s, "Example.com ", checker=checker))
    assert seen == [("example.com", "selector1")] and out["checked_at"]
    h = run(health.summary(s, st, CONFIG, today=date(2026, 12, 2)))
    assert h["dns"]["checks"][0]["name"] == "SPF" and h["dns"]["domain"] == "example.com"
    with pytest.raises(ValueError):
        run(health.run_dns(s, "", checker=checker))
