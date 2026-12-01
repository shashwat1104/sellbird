"""Sign in the Microsoft 365 mailbox by code (Phase 2, step 2b).

Sellbird's own sign-in (``sellbird microsoft auth``) sends the browser back to
http://localhost:8766 on the machine running it. On a server, that is the
server, which the founder's browser cannot reach. This uses Microsoft's
device code sign-in instead: the server prints a short code, the founder
types it at microsoft.com/devicelogin on any device and signs in there.

The result is stored exactly where and how Sellbird stores its own sign-in
(``microsoft._store_authorized``): data/m365_token.json, owner-only, and only
if the account that signed in is the mailbox in the config (persona.email).
No password ever reaches the server. The Entra app needs "Allow public
client flows" on.
"""

from __future__ import annotations

import time

import httpx

GRANT = "urn:ietf:params:oauth:grant-type:device_code"


class LoginError(RuntimeError):
    pass


def device_login(client_id: str, tenant: str, *, expected_address: str = "", out=print,
                 transport=None, sleep=time.sleep, clock=time.monotonic) -> bool:
    from sellbird.integrations import microsoft as ms

    if not client_id:
        raise LoginError("M365_CLIENT_ID is missing from .env.")
    tenant = tenant or "organizations"
    base = f"{ms.LOGIN}/{tenant}/oauth2/v2.0"
    with httpx.Client(timeout=30, transport=transport) as client:
        start = client.post(f"{base}/devicecode", data={"client_id": client_id, "scope": ms.SCOPE})
        if start.status_code != 200:
            raise LoginError(f"Microsoft refused to start the sign-in ({start.status_code}): "
                             f"{start.text[:200]}")
        info = start.json()
        out("")
        out(f"  1. On any phone or computer, open {info.get('verification_uri', 'https://microsoft.com/devicelogin')}")
        out(f"  2. Type this code: {info['user_code']}")
        out(f"  3. Sign in as {expected_address or 'the mailbox'} and accept.")
        out("  Waiting for you (the code works for about 15 minutes)...")
        interval = max(1, int(info.get("interval", 5)))
        deadline = clock() + int(info.get("expires_in", 900))
        while clock() < deadline:
            sleep(interval)
            resp = client.post(f"{base}/token", data={
                "grant_type": GRANT, "client_id": client_id, "device_code": info["device_code"]})
            data = resp.json() if resp.content else {}
            error = data.get("error", "")
            if resp.status_code == 200 and not error:
                break
            if error == "authorization_pending":
                continue
            if error == "slow_down":
                interval += 5
                continue
            if error in ("authorization_declined", "access_denied"):
                raise LoginError("The sign-in was declined. Nothing was saved.")
            if error in ("expired_token", "code_expired"):
                raise LoginError("The code expired. Run the command again.")
            raise LoginError(f"Sign-in failed: {error or resp.status_code} "
                             f"{str(data.get('error_description', ''))[:200]}")
        else:
            raise LoginError("The code expired. Run the command again.")
    if not data.get("refresh_token"):
        raise LoginError("Microsoft returned no lasting sign-in (offline_access missing). Nothing saved.")
    record = {"refresh_token": data["refresh_token"], "tenant": tenant,
              "scope": data.get("scope", ms.SCOPE), "obtained_at": int(time.time())}
    return ms._store_authorized(record, data.get("access_token", ""), save=None,
                                expected_address=expected_address or None, transport=transport)


def configure(parser):
    """yoisho-microsoft-login: connect the sending mailbox by code."""
    def _main(args):
        import sys

        from sellbird.config import load_config, load_env
        from sellbird.integrations.mail_provider import identity_from_config

        env = load_env()
        address = identity_from_config(load_config()).address
        if not address:
            sys.exit("Set persona.email (the sending mailbox) in the config first.")
        try:
            ok = device_login(env.m365_client_id, env.m365_tenant_id, expected_address=address)
        except LoginError as e:
            sys.exit(str(e))
        if ok:
            print(f"\n  Connected {address}. Test it with: python -m sellbird microsoft test")
        sys.exit(0 if ok else 1)
    return _main
