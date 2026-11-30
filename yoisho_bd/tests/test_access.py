"""The online address gate (D13). Fictional addresses and keys only."""

import asyncio
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm

from yoisho_bd import access, server
from yoisho_bd.commands import tunnel_token

HOST = "bd.example.com"
TEAM = "exampleteam"
AUD = "a" * 64
ENV = {"YOISHO_ACCESS_HOST": HOST, "YOISHO_ACCESS_TEAM": TEAM, "YOISHO_ACCESS_AUD": AUD,
       "YOISHO_ACCESS_EMAILS": "Founder@Example.com, team@example.org"}
DASH_TOKEN = "t" * 43
LOCAL = "127.0.0.1:5555"


def make_key(kid):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update(kid=kid, alg="RS256", use="sig")
    return key, jwk


KEY, JWK = make_key("k1")
OTHER, _ = make_key("k2")


def sign(key=KEY, kid="k1", **over):
    now = int(time.time())
    claims = {"aud": [AUD], "iss": f"https://{TEAM}.cloudflareaccess.com", "email": "founder@example.com",
              "iat": now, "exp": now + 600, "type": "app"}
    claims.update(over)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key,
                      algorithm="RS256", headers={"kid": kid})


class Fetch:
    def __init__(self):
        self.calls = 0

    async def __call__(self):
        self.calls += 1
        return {"keys": [JWK]}


class Echo:
    """Stands in for the app: records the request it was handed."""

    def __init__(self):
        self.seen = None

    async def __call__(self, scope, receive, send):
        self.seen = scope
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def gate(fetch=None):
    cfg = access.load(ENV)
    app = Echo()
    keys = access.SigningKeys(cfg.certs_url, fetch=fetch or Fetch())
    return access.AccessGate(app, cfg, lambda: DASH_TOKEN, LOCAL, keys=keys), app


def call(g, headers):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "GET", "path": "/api/yoisho/orgs",
             "headers": [(k.encode(), v.encode()) for k, v in headers]}
    asyncio.run(g(scope, receive, send))
    return sent[0]["status"]


def headers_of(scope):
    out = {}
    for k, v in scope["headers"]:
        out.setdefault(k.decode(), []).append(v.decode())
    return out


def test_load_settings():
    assert access.load({}) is None
    cfg = access.load(ENV)
    assert cfg.emails == {"founder@example.com", "team@example.org"}
    assert cfg.certs_url == f"https://{TEAM}.cloudflareaccess.com/cdn-cgi/access/certs"
    assert access.team_name(f"https://{TEAM}.cloudflareaccess.com/") == TEAM
    with pytest.raises(access.AccessConfigError):
        access.load({**ENV, "YOISHO_ACCESS_AUD": ""})
    with pytest.raises(access.AccessConfigError):
        access.load({**ENV, "YOISHO_ACCESS_TEAM": "evil.example.com/x"})
    with pytest.raises(access.AccessConfigError):
        access.load({**ENV, "YOISHO_ACCESS_EMAILS": "not an email"})


def test_loopback_passes_untouched():
    g, app = gate()
    assert call(g, [("host", LOCAL), ("authorization", "Bearer mine")]) == 200
    assert headers_of(app.seen)["authorization"] == ["Bearer mine"]


def test_signed_in_founder_reaches_app_as_loopback():
    g, app = gate()
    status = call(g, [("host", HOST), ("origin", f"https://{HOST}"), ("cookie", "CF_Authorization=x"),
                      ("authorization", "Bearer forged"), ("cf-access-jwt-assertion", sign())])
    assert status == 200
    h = headers_of(app.seen)
    assert h["host"] == [LOCAL]
    assert h["origin"] == [f"http://{LOCAL}"]
    assert h["authorization"] == [f"Bearer {DASH_TOKEN}"]
    assert "cookie" not in h and "cf-access-jwt-assertion" not in h
    assert app.seen["state"]["access_email"] == "founder@example.com"


@pytest.mark.parametrize("assertion", [
    None,
    "not-a-token",
    sign(email="stranger@example.net"),
    sign(aud=["b" * 64]),
    sign(iss="https://otherteam.cloudflareaccess.com"),
    sign(exp=int(time.time()) - 3600),
    sign(key=OTHER, kid="k2"),
    sign(key=OTHER, kid="k1"),
    sign(type="service"),
    sign(email=None),
])
def test_refused(assertion):
    g, app = gate()
    headers = [("host", HOST)] + ([("cf-access-jwt-assertion", assertion)] if assertion else [])
    assert call(g, headers) == 403
    assert app.seen is None


def test_cloudflare_request_on_other_host_refused():
    g, app = gate()
    assert call(g, [("host", LOCAL), ("cf-ray", "1"), ("cf-access-jwt-assertion", sign())]) == 403
    assert call(g, [("host", "other.example.com"), ("cf-access-jwt-assertion", sign())]) == 403
    assert app.seen is None


def test_cross_site_origin_left_for_sellbird_guard():
    g, app = gate()
    call(g, [("host", HOST), ("origin", "https://evil.example.net"), ("cf-access-jwt-assertion", sign())])
    assert headers_of(app.seen)["origin"] == ["https://evil.example.net"]


def test_keys_cached_and_refetch_limited():
    fetch = Fetch()
    now = [1000.0]
    g, _ = gate(fetch)
    g.keys = access.SigningKeys(g.cfg.certs_url, fetch=fetch, clock=lambda: now[0])
    for _ in range(3):
        assert call(g, [("host", HOST), ("cf-access-jwt-assertion", sign())]) == 200
    assert fetch.calls == 1
    unknown = [("host", HOST), ("cf-access-jwt-assertion", sign(key=OTHER, kid="k9"))]
    for _ in range(3):  # an unknown key id: no refetch within the gap
        assert call(g, unknown) == 403
    assert fetch.calls == 1
    now[0] += access.KEYS_MIN_GAP + 1
    for _ in range(3):  # then once
        call(g, unknown)
    assert fetch.calls == 2
    now[0] += access.KEYS_MAX_AGE + 1  # stale keys are fetched again
    assert call(g, [("host", HOST), ("cf-access-jwt-assertion", sign())]) == 200
    assert fetch.calls == 3


def test_keys_unreachable_fails_closed():
    async def down():
        raise OSError("no network")
    g, app = gate(down)
    assert call(g, [("host", HOST), ("cf-access-jwt-assertion", sign())]) == 403
    assert app.seen is None


def test_full_stack_through_sellbird_guard(tmp_path, monkeypatch):
    import sellbird.dashboard as dash
    from yoisho_bd import api
    from yoisho_bd.store import Store

    s = Store(str(tmp_path / "bd.db"))
    asyncio.run(s.init())
    api.use_store(s)
    monkeypatch.setattr(access, "load_from_project", lambda: access.load(ENV))
    monkeypatch.setattr(dash.token_store, "get", lambda: DASH_TOKEN)
    app = server.build(5555)
    app.keys = access.SigningKeys(app.cfg.certs_url, fetch=Fetch())
    client = TestClient(app, base_url=f"https://{HOST}")
    try:
        ok = client.get("/api/yoisho/orgs", headers={"cf-access-jwt-assertion": sign()})
        assert ok.status_code == 200
        made = client.post("/api/yoisho/orgs", json={"name": "Gate Example"},
                           headers={"cf-access-jwt-assertion": sign(), "origin": f"https://{HOST}"})
        assert made.status_code == 200
        assert client.get("/api/yoisho/orgs").status_code == 403
        cross = client.post("/api/yoisho/orgs", json={"name": "Cross Example"},
                            headers={"cf-access-jwt-assertion": sign(), "origin": "https://evil.example.net"})
        assert cross.status_code == 403
    finally:
        api.use_store(None)


def test_tunnel_token_from_paste():
    key = "eyJ" + "A" * 150
    assert tunnel_token(key) == key
    assert tunnel_token(f"sudo cloudflared service install {key}") == key
    assert tunnel_token("short") == ""


def test_auth_js_sends_own_cookies():
    script = server.auth_js()
    assert "o.credentials = 'same-origin';" in script
    assert "o.credentials = 'omit';" not in script
    assert "mode = 'same-origin'" in script
