"""Yoisho BD OS terminal commands (``sellbird yoisho-...``)."""

from __future__ import annotations

import asyncio

from yoisho_bd.store import Store


def configure_import(parser):
    parser.add_argument("csv_path", help="CSV with a header row; see yoisho_bd/importer.py")

    def _main(args):
        from yoisho_bd.importer import import_csv

        async def go():
            store = Store.for_sellbird()
            await store.init()
            result = await import_csv(store, args.csv_path)
            print(result.summary())
            for line in result.errors:
                print("  " + line)
        asyncio.run(go())
    return _main


def configure_status(parser):
    def _main(args):
        async def go():
            store = Store.for_sellbird()
            await store.init()
            counts = await store.counts()
            print("Yoisho BD OS records:")
            for key, value in counts.items():
                print(f"  {key.replace('_', ' ')}: {value}")
        asyncio.run(go())
    return _main


def configure_score(parser):
    """yoisho-score: rescore every organization from stored evidence."""
    def _main(args):
        async def go():
            from yoisho_bd import scoring
            store = Store.for_sellbird()
            await store.init()
            n = await scoring.score_all(store)
            print(f"Scored {n} organizations.")
        asyncio.run(go())
    return _main


TUNNEL_TOKEN_RE = r"[A-Za-z0-9+/=_-]{100,}"


def tunnel_token(text: str) -> str:
    """The tunnel key from what was pasted: the key alone, or Cloudflare's
    whole install command with the key at the end. Empty if none."""
    import re
    found = re.findall(TUNNEL_TOKEN_RE, text or "")
    return found[-1] if found else ""


def configure_online(parser):
    """yoisho-online: set up, check or switch off the online address (D13).
    The address, team, emails and tunnel key live only in .env."""
    parser.add_argument("action", nargs="?", default="status", choices=["setup", "status", "off"])

    def _main(args):
        from getpass import getpass

        from dotenv import dotenv_values

        from sellbird.dashboard import ENV_FILE, _write_env_file
        from yoisho_bd import access

        env = {k: v or "" for k, v in dotenv_values(ENV_FILE).items()} if ENV_FILE.exists() else {}
        if args.action == "off":
            _write_env_file({"YOISHO_ACCESS_HOST": "", "COMPOSE_PROFILES": ""})
            print("Online address switched off. Apply it with:\n"
                  "  sudo -u yoisho -H docker compose --profile online rm -sf cloudflared && "
                  "sudo -u yoisho -H docker compose restart sellbird")
            return
        if args.action == "setup":
            host = input("Online address (no https://): ").strip().lower().removeprefix("https://").rstrip("/")
            emails = input("Emails allowed to sign in, separated by commas: ").strip()
            team = access.team_name(input("Zero Trust team name (the part before .cloudflareaccess.com): "))
            aud = input("Application Audience (AUD) tag: ").strip()
            token = tunnel_token(getpass("Tunnel token (typing stays hidden, press Enter when done): "))
            if not token:
                raise SystemExit("No tunnel token found in what you typed. Nothing saved.")
            updates = {"YOISHO_ACCESS_HOST": host, "YOISHO_ACCESS_TEAM": team,
                       "YOISHO_ACCESS_AUD": aud, "YOISHO_ACCESS_EMAILS": emails.replace(" ", "")}
            try:
                access.load(updates)
            except access.AccessConfigError as e:
                raise SystemExit(str(e).replace("Run yoisho-online again.", "Nothing saved."))
            _write_env_file({**updates, "CLOUDFLARE_TUNNEL_TOKEN": token, "COMPOSE_PROFILES": "online"})
            print("\nSaved. Start it with:\n  sudo -u yoisho -H docker compose up -d && "
                  "sudo -u yoisho -H docker compose restart sellbird")
            return
        try:
            cfg = access.load(env)
        except access.AccessConfigError as e:
            raise SystemExit(str(e))
        if cfg is None:
            print("Online address: off.")
            return
        print(f"Online address: https://{cfg.host}")
        print(f"Cloudflare team: {cfg.team}")
        print(f"Allowed emails: {', '.join(sorted(cfg.emails))}")
        print("Tunnel token: " + ("saved" if env.get("CLOUDFLARE_TUNNEL_TOKEN") else "missing"))
        print("Connector container: " + ("on" if "online" in env.get("COMPOSE_PROFILES", "") else "off"))
    return _main
