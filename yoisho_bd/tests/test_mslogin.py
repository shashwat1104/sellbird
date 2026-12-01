"""Phase 2 step 2b: Microsoft sign-in by code. Fictional accounts, no network."""

import httpx
import pytest

from sellbird.integrations import microsoft as ms
from yoisho_bd.mslogin import LoginError, device_login

ADDRESS = "outreach@example.com"


def transport(token_replies, me=ADDRESS, start_status=200):
    replies = list(token_replies)
    calls = {"token": 0}

    def handle(request: httpx.Request):
        url = str(request.url)
        if url.endswith("/devicecode"):
            return httpx.Response(start_status, json={
                "user_code": "ABCD-1234", "device_code": "dev-1", "interval": 1,
                "expires_in": 60, "verification_uri": "https://microsoft.com/devicelogin"})
        if url.endswith("/token"):
            calls["token"] += 1
            status, body = replies.pop(0)
            return httpx.Response(status, json=body)
        if "/me" in url:
            return httpx.Response(200, json={"mail": me})
        return httpx.Response(404)
    return httpx.MockTransport(handle), calls


@pytest.fixture
def saved(monkeypatch):
    box = []
    monkeypatch.setattr(ms, "_save_token", box.append)
    return box


def login(t, **kw):
    lines = []
    clock = iter(range(0, 10_000))
    ok = device_login("client-1", "tenant-1", expected_address=ADDRESS, out=lines.append,
                      transport=t, sleep=lambda s: None, clock=lambda: next(clock), **kw)
    return ok, lines


PENDING = (400, {"error": "authorization_pending"})
GOOD = (200, {"refresh_token": "r1", "access_token": "a1", "scope": "Mail.Send"})


def test_waits_then_saves(saved):
    t, calls = transport([PENDING, (400, {"error": "slow_down"}), GOOD])
    ok, lines = login(t)
    assert ok and calls["token"] == 3
    assert saved[0]["refresh_token"] == "r1" and saved[0]["tenant"] == "tenant-1"
    assert any("ABCD-1234" in line for line in lines)


def test_wrong_account_saves_nothing(saved, capsys):
    t, _ = transport([GOOD], me="someone.else@example.com")
    ok, _ = login(t)
    assert not ok and saved == []


@pytest.mark.parametrize("reply,message", [
    ((400, {"error": "authorization_declined"}), "declined"),
    ((400, {"error": "expired_token"}), "expired"),
    ((400, {"error": "invalid_client", "error_description": "public client flows off"}), "invalid_client"),
    ((200, {"access_token": "a1"}), "no lasting sign-in"),
])
def test_failures_save_nothing(saved, reply, message):
    t, _ = transport([reply])
    with pytest.raises(LoginError, match=message):
        login(t)
    assert saved == []


def test_start_refused(saved):
    t, _ = transport([], start_status=400)
    with pytest.raises(LoginError, match="refused"):
        login(t)


def test_no_client_id():
    with pytest.raises(LoginError, match="M365_CLIENT_ID"):
        device_login("", "t")


def test_code_runs_out(saved):
    t, _ = transport([PENDING] * 200)
    with pytest.raises(LoginError, match="expired"):
        login(t)
    assert saved == []
