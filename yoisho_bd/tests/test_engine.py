"""Phase 2 step 2a: the Yoisho work cycle and contact time zones. No network."""

import asyncio

import pytest

from yoisho_bd import engine


class Brain:
    def __init__(self, problem="", within=True, paused=""):
        self.problem, self.within, self.paused_reason = problem, within, paused

    async def preflight(self):
        return self.problem

    async def is_within_budget(self, *a, **k):
        return self.within


class State:
    def __init__(self):
        self.held = []

    async def get_state_summary(self):
        return {}


class Handler:
    def __init__(self, result=True):
        self.result, self.calls = result, 0
        self.last_read_problem = "inbox unreadable"

    async def run(self):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class Sender:
    is_native = True
    cold_only = False

    def __init__(self):
        self.calls = 0

    async def run(self):
        self.calls += 1

    async def cold_due_in_window(self):
        return False


class Config:
    class usage:
        max_daily_claude_percent = 80


@pytest.fixture
def patched(monkeypatch):
    import sellbird.extensions
    import sellbird.main
    import sellbird.sending_mode
    seen = {"ticks": 0, "held": []}

    async def noop(*a, **k):
        return None

    async def ticks(*a, **k):
        seen["ticks"] += 1

    async def record(state, reason):
        seen["held"].append(reason)

    monkeypatch.setattr(sellbird.sending_mode, "sync_sending_mode", noop)
    monkeypatch.setattr(sellbird.extensions, "run_tick_steps", ticks)
    monkeypatch.setattr(sellbird.main, "record_send_phase", record)
    monkeypatch.setattr(sellbird.main, "in_quiet_hours", lambda c: False)
    monkeypatch.setattr(sellbird.main, "sends_through_quiet_hours", lambda c: True)
    return seen


def run(brain, handler, sender):
    return asyncio.run(engine.cycle(Config, State(), brain, sender, handler))


def test_reads_then_sends(patched):
    h, s = Handler(True), Sender()
    assert "handled" in run(Brain(), h, s)
    assert (h.calls, s.calls, patched["ticks"]) == (1, 1, 1)
    assert patched["held"] == [""]


@pytest.mark.parametrize("result", [False, None, RuntimeError("inbox down")])
def test_unread_replies_hold_sending(patched, result):
    h, s = Handler(result), Sender()
    assert "nothing sent" in run(Brain(), h, s)
    assert s.calls == 0
    assert patched["held"] == ["inbox unreadable"]


def test_paused_brain_holds_sending(patched):
    s = Sender()
    run(Brain(paused="Claude login expired"), Handler(True), s)
    assert s.calls == 0


def test_preflight_problem_does_nothing(patched):
    h, s = Handler(True), Sender()
    assert run(Brain(problem="not logged in"), h, s).startswith("paused")
    assert (h.calls, s.calls) == (0, 0)


def test_budget_limit_does_nothing(patched):
    h, s = Handler(True), Sender()
    assert "limit" in run(Brain(within=False), h, s)
    assert (h.calls, s.calls) == (0, 0)


def test_quiet_hours_with_nothing_due(patched, monkeypatch):
    import sellbird.main
    monkeypatch.setattr(sellbird.main, "in_quiet_hours", lambda c: True)
    h, s = Handler(True), Sender()
    assert run(Brain(), h, s) == "quiet hours, nothing due"
    assert (h.calls, s.calls) == (0, 0)


def test_never_runs_scout_or_writer():
    source = open(engine.__file__, encoding="utf-8").read()
    assert "Scout" not in source.replace("(Scout)", "") and "Writer(" not in source


@pytest.mark.parametrize("country,zone", [
    ("India", "Asia/Kolkata"), (" IN ", "Asia/Kolkata"), ("Japan", "Asia/Tokyo"),
    ("JP", "Asia/Tokyo"), ("日本", "Asia/Tokyo"), ("Germany", ""), ("", ""),
])
def test_zone_for_country(country, zone):
    assert engine.zone_for_country(country) == zone
