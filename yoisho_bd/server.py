"""The Yoisho BD OS app: Sellbird's dashboard, rebranded, with Yoisho's pages in it.

Uses ``sellbird.dashboard.build_app`` (docs/extensions.md). Yoisho's routes
come first and every built-in route keeps working underneath. Sellbird's
sign-in guard stays in place. For the online address (D13), ``access.AccessGate``
wraps the whole app when .env sets YOISHO_ACCESS_HOST.

    /                   Sellbird's dashboard page, titled Yoisho BD OS
    /static/app.js      Sellbird's script with the Yoisho bridge added just
                        before its first screen is drawn (adds the Pipeline
                        place: Organizations, Opportunities, Tasks, Contacts)
    /static/app.css     Sellbird's styles plus the Yoisho theme (orange, glass)
    /static/auth.js     Sellbird's script, with API calls sending this site's own
                        cookies, so Cloudflare's sign-in cookie reaches the tunnel
    /static/yoisho-logo The logo from private/brand/, if present
    /static/yoisho-icon The tab icon from private/brand/icon.png, if present
    /static/yoisho/...  Yoisho assets (favicon)

Sellbird's own files are read, never edited. If an update moves the line the
bridge is placed before, the bridge is appended at the end instead: it still
works, only a deep link straight to a Pipeline page then opens Today first.

Pages and assets are public paths in Sellbird's guard (they hold no data).
Every record comes through /api/yoisho/..., which needs the token.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, PlainTextResponse, Response

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
PROJECT = HERE.parent
PRIVATE_BRAND = PROJECT / "private" / "brand"
LOGO_NAMES = ("logo.svg", "logo.png", "logo.webp")
ICON_NAMES = ("icon.png", "icon.webp", "icon.svg")
TYPES = {".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml",
         ".png": "image/png", ".webp": "image/webp"}
NO_CACHE = {"Cache-Control": "no-cache"}

APP_START = "showTab(fromHash(), {fromHash: true, focus: false, initial: true});"
TITLE_LINE = "document.title = id === 'today' || !pageName ? 'Sellbird' : pageName + ' · Sellbird';"
TITLE_NEW = "document.title = id === 'today' || !pageName ? 'Yoisho BD OS' : pageName + ' · Yoisho BD OS';"
STAT_TITLE = "document.title = page.title + ' · Sellbird';"
STAT_TITLE_NEW = "document.title = page.title + ' · Yoisho BD OS';"

pages = APIRouter()


def _sellbird_web() -> Path:
    import sellbird.dashboard as dash
    return dash.WEB_DIR


def _brand(names) -> Path | None:
    for name in names:
        path = PRIVATE_BRAND / name
        if path.is_file():
            return path
    return None


def _logo() -> Path | None:
    return _brand(LOGO_NAMES)


def page_html() -> str:
    html = (_sellbird_web() / "index.html").read_text(encoding="utf-8")
    html = html.replace("<title>Sellbird</title>", "<title>Yoisho BD OS</title>", 1)
    icon = "/static/yoisho-icon" if _brand(ICON_NAMES) else "/static/yoisho/mark.svg"
    return html.replace("/static/sellbird-mark.svg", icon)


def app_js() -> str:
    script = (_sellbird_web() / "app.js").read_text(encoding="utf-8")
    bridge = (WEB / "bridge.js").read_text(encoding="utf-8")
    script = script.replace(TITLE_LINE, TITLE_NEW, 1).replace(STAT_TITLE, STAT_TITLE_NEW, 1)
    if APP_START in script:
        return script.replace(APP_START, bridge + "\n" + APP_START, 1)
    return script + "\n" + bridge


@pages.get("/")
async def home():
    return HTMLResponse(page_html(), headers=NO_CACHE)


@pages.get("/static/app.js")
async def bridged_js():
    return Response(app_js(), media_type="text/javascript", headers=NO_CACHE)


AUTH_OMIT = "  o.credentials = 'omit';"
AUTH_SAME = "  o.credentials = 'same-origin';"


def auth_js() -> str:
    """Same-origin only, as before: the token still never leaves this site."""
    script = (_sellbird_web() / "auth.js").read_text(encoding="utf-8")
    return script.replace(AUTH_OMIT, AUTH_SAME, 1)


@pages.get("/static/auth.js")
async def auth_script():
    return Response(auth_js(), media_type="text/javascript", headers=NO_CACHE)


@pages.get("/static/app.css")
async def themed_css():
    base = (_sellbird_web() / "app.css").read_text(encoding="utf-8")
    theme = (WEB / "theme.css").read_text(encoding="utf-8")
    return Response(base + "\n\n/* ── Yoisho theme ── */\n" + theme,
                    media_type="text/css", headers=NO_CACHE)


@pages.get("/static/yoisho-icon")
async def icon():
    return _brand_file(_brand(ICON_NAMES))


@pages.get("/static/yoisho-logo")
async def logo():
    return _brand_file(_logo())


def _brand_file(path: Path | None):
    if path is None:
        return PlainTextResponse("not found", status_code=404)
    return Response(path.read_bytes(), media_type=TYPES.get(path.suffix, "image/png"),
                    headers={"Cache-Control": "public, max-age=3600",
                             # an SVG logo can hold script: never let it run
                             "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})


@pages.get("/static/yoisho/{name}")
async def asset(name: str):
    target = (WEB / name).resolve()
    if not target.is_file() or target.parent != WEB.resolve() or target.suffix not in TYPES:
        return PlainTextResponse("not found", status_code=404)
    return Response(target.read_bytes(), media_type=TYPES[target.suffix], headers=NO_CACHE)


def build(port: int = 5555):
    import sellbird.dashboard as dash
    from yoisho_bd import access

    app = dash.build_app(routers=[pages])
    cfg = access.load_from_project()
    if cfg is None:
        return app
    log = logging.getLogger("yoisho.access")
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s [%(name)s] %(levelname)s: %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False
    return access.AccessGate(app, cfg, dash.token_store.get, f"127.0.0.1:{port}")


def configure_dashboard(parser):
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5555)
    parser.add_argument("--url", action="store_true", help="Print the private link and exit")

    def _main(args):
        import uvicorn

        import sellbird.dashboard as dash
        from sellbird import dashboard_instance

        from yoisho_bd import access

        bind = dash._check_loopback_bind(args.host)
        url = dash.dashboard_url(args.host, args.port)
        if args.url:
            print(url)
            return
        print("\n  Yoisho BD OS running. Open this link to sign in:\n\n    " + url + "\n")
        print("  Keep the link private: it opens the dashboard for anyone who has it.\n")
        dashboard_instance.write(dash.DB_PATH.parent, host=bind, port=args.port,
                                 instance=dash.INSTANCE_ID)
        try:
            app = build(args.port)
        except access.AccessConfigError as e:
            raise SystemExit(str(e))
        if isinstance(app, access.AccessGate):
            print(f"  Online at https://{app.cfg.host} for {len(app.cfg.emails)} allowed emails.\n")
        uvicorn.run(app, host=bind, port=args.port, log_level="warning",
                    proxy_headers=False, server_header=False, date_header=False)

    return _main
