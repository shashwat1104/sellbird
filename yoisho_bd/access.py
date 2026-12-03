"""The online address (decision D13): Cloudflare Tunnel plus Cloudflare Access.

Cloudflare Access signs people in with a one-time email code and sends each
request on with a signed token (the ``Cf-Access-Jwt-Assertion`` header). This
gate sits in front of the whole app and is the second lock:

- A request for the online address, or any request that came through
  Cloudflare, must carry a token signed by your Cloudflare team, made for this
  app (its audience tag), not expired, for an email on your list. Anything
  else gets 403 and never reaches the app.
- A request that passes is handed on as if it came from the server itself:
  Host and Origin become the loopback address and the dashboard token is
  attached, so Sellbird's own guard stays in place unchanged.
- Requests on 127.0.0.1 (the SSH tunnel) skip the gate and still need the
  private link, as before.

Settings, all in .env (``yoisho-online`` writes them):

    YOISHO_ACCESS_HOST    the online address, e.g. bd.example.com
    YOISHO_ACCESS_TEAM    your Zero Trust team name (<team>.cloudflareaccess.com)
    YOISHO_ACCESS_AUD     the Access application's audience tag
    YOISHO_ACCESS_EMAILS  comma-separated emails allowed in

With no YOISHO_ACCESS_HOST the gate is off. With the host set and anything
else missing, the server refuses to start.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from dataclasses import dataclass

ASSERTION = "cf-access-jwt-assertion"
KEYS_MAX_AGE = 3600      # refetch Cloudflare's signing keys at least hourly
KEYS_MIN_GAP = 30        # and at most every 30 seconds on an unknown key
TEAM_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
HOST_RE = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}$")
EMAIL_RE = re.compile(r"^[^@\s,]+@[^@\s,]+\.[a-z]{2,}$")


class AccessConfigError(ValueError):
    pass


@dataclass(frozen=True)
class AccessConfig:
    host: str
    team: str
    aud: str
    emails: frozenset[str]

    @property
    def issuer(self) -> str:
        return f"https://{self.team}.cloudflareaccess.com"

    @property
    def certs_url(self) -> str:
        return self.issuer + "/cdn-cgi/access/certs"


def team_name(value: str) -> str:
    """'yoisho', 'yoisho.cloudflareaccess.com' or the https URL → 'yoisho'."""
    v = (value or "").strip().lower()
    v = re.sub(r"^https?://", "", v).rstrip("/")
    v = v.removesuffix(".cloudflareaccess.com")
    return v


def load(env: dict[str, str] | None = None) -> AccessConfig | None:
    env = dict(os.environ) if env is None else env
    host = (env.get("YOISHO_ACCESS_HOST") or "").strip().lower()
    if not host:
        return None
    team = team_name(env.get("YOISHO_ACCESS_TEAM", ""))
    aud = (env.get("YOISHO_ACCESS_AUD") or "").strip()
    emails = frozenset(e.strip().lower() for e in (env.get("YOISHO_ACCESS_EMAILS") or "").split(",")
                       if e.strip())
    problems = []
    if not HOST_RE.match(host):
        problems.append("YOISHO_ACCESS_HOST is not a web address")
    if not TEAM_RE.match(team):
        problems.append("YOISHO_ACCESS_TEAM is missing or not a team name")
    if not re.fullmatch(r"[0-9a-f]{32,128}", aud):
        problems.append("YOISHO_ACCESS_AUD is missing or not an audience tag")
    if not emails or not all(EMAIL_RE.match(e) for e in emails):
        problems.append("YOISHO_ACCESS_EMAILS is missing or holds something other than emails")
    if problems:
        raise AccessConfigError("The online address is half set up, so the server will not start: "
                                + "; ".join(problems) + ". Run yoisho-online again.")
    return AccessConfig(host, team, aud, emails)


def load_from_project() -> AccessConfig | None:
    """Settings from .env, with the process environment on top."""
    from dotenv import dotenv_values

    from sellbird.paths import PROJECT_ROOT
    env = {k: v or "" for k, v in dotenv_values(PROJECT_ROOT / ".env").items()}
    env.update({k: v for k, v in os.environ.items() if k.startswith("YOISHO_ACCESS_")})
    return load(env)


class SigningKeys:
    """Cloudflare's public keys for the team, fetched and kept for an hour."""

    def __init__(self, url: str, fetch=None, clock=time.monotonic):
        self.url = url
        self._fetch = fetch or self._http_fetch
        self._clock = clock
        self._keys: dict[str, object] = {}
        self._fetched = None
        self._tried = float("-inf")
        self._lock = asyncio.Lock()

    async def _http_fetch(self) -> dict:
        import httpx
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            r = await client.get(self.url)
            r.raise_for_status()
            return r.json()

    def _fresh(self) -> bool:
        return self._fetched is not None and self._clock() - self._fetched < KEYS_MAX_AGE

    async def get(self, kid: str):
        """The key for this id, or None. Stale keys are never used."""
        if self._fresh() and kid in self._keys:
            return self._keys[kid]
        async with self._lock:
            if self._fresh() and (kid in self._keys or self._clock() - self._tried < KEYS_MIN_GAP):
                return self._keys.get(kid)
            self._tried = self._clock()
            import jwt
            keys = {}
            for jwk in (await self._fetch() or {}).get("keys", []):
                try:
                    keys[str(jwk["kid"])] = jwt.PyJWK(jwk, algorithm="RS256").key
                except Exception:
                    continue
            if keys:
                self._keys, self._fetched = keys, self._clock()
            return self._keys.get(kid) if self._fresh() else None


async def verify(token: str, cfg: AccessConfig, keys: SigningKeys) -> str:
    """The signed-in email, or raise ValueError."""
    import jwt
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as e:
        raise ValueError("unreadable sign-in token") from e
    if header.get("alg") != "RS256" or not header.get("kid"):
        raise ValueError("unexpected sign-in token")
    try:
        key = await keys.get(str(header["kid"]))
    except Exception as e:
        raise ValueError("could not load Cloudflare's signing keys") from e
    if key is None:
        raise ValueError("sign-in token signed by an unknown key")
    try:
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=cfg.aud, issuer=cfg.issuer,
                            leeway=30, options={"require": ["exp", "iat", "aud", "iss"]})
    except jwt.PyJWTError as e:
        raise ValueError("sign-in token not valid: " + str(e)) from e
    if claims.get("type", "app") != "app":
        raise ValueError("not a person's sign-in")
    email = str(claims.get("email") or "").strip().lower()
    if email not in cfg.emails:
        raise ValueError("this email is not on the list")
    return email


_log = logging.getLogger("yoisho.access")


class AccessGate:
    """ASGI middleware in front of the whole app. See the module docstring."""

    def __init__(self, app, cfg: AccessConfig, token_get, local_host: str, keys: SigningKeys | None = None):
        self.app = app
        self.cfg = cfg
        self.token_get = token_get
        self.local_host = local_host.lower().encode("latin-1")
        self.keys = keys or SigningKeys(cfg.certs_url)

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = [(k.lower(), v) for k, v in scope.get("headers") or []]
        names = {k for k, _ in headers}
        hosts = [v.decode("latin-1").lower() for k, v in headers if k == b"host"]
        host = hosts[0].rsplit(":", 1)[0] if len(hosts) == 1 else ""
        via_cloudflare = host == self.cfg.host or b"cf-ray" in names or ASSERTION.encode() in names
        if not via_cloudflare:
            return await self.app(scope, receive, send)

        path = scope.get("path", "")

        async def deny(why: str):
            _log.warning("online request refused: %s %s (%s)", scope.get("method", "WS"), path, why)
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            body = json.dumps({"error": "access_denied",
                               "message": "Sign in at https://" + self.cfg.host + " with an allowed email. ("
                               + why + ")"}).encode()
            await send({"type": "http.response.start", "status": 403,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"content-length", str(len(body)).encode()),
                                    (b"cache-control", b"no-store")]})
            await send({"type": "http.response.body", "body": body})

        if host != self.cfg.host:
            return await deny("wrong address")
        assertions = [v.decode("latin-1") for k, v in headers if k == ASSERTION.encode()]
        if len(assertions) != 1:
            return await deny("no Cloudflare sign-in on this request")
        try:
            email = await verify(assertions[0], self.cfg, self.keys)
        except ValueError as e:
            return await deny(str(e))
        try:
            token = self.token_get()
        except Exception:
            return await deny("the dashboard token could not be loaded")

        public_origin = ("https://" + self.cfg.host).encode()
        out = []
        for k, v in headers:
            if k in (b"host", b"authorization", b"cookie", ASSERTION.encode()):
                continue
            if k == b"origin" and v.lower() == public_origin:
                v = b"http://" + self.local_host
            out.append((k, v))
        out.append((b"host", self.local_host))
        out.append((b"authorization", b"Bearer " + token.encode("ascii")))
        state = dict(scope.get("state") or {})
        state["access_email"] = email

        async def send_logged(message):
            if message["type"] == "http.response.start" and (message["status"] >= 400 or path.startswith("/api/")):
                (_log.warning if message["status"] >= 400 else _log.info)(
                    "online %s %s -> %s", scope.get("method", "WS"), path, message["status"])
            await send(message)
        return await self.app({**scope, "headers": out, "state": state}, receive, send_logged)
