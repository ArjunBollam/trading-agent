"""The web page's server: a JSON API over what the command line does, plus the page itself.

It reads what the other processes write (the scanner's state file, the journal, the kill-switch files)
and changes things only through the same files and commands the command line uses, so the page, the
command line and an AI tool all see one state. It never talks to Robinhood itself, except by running
the read-only `paperbot scan` command when asked. The Charts tab and the alerts read market data (candles and trades,
read-only) from Alpaca, and overnight (24-hour market) candles from Robinhood with the scanner's sign-in, borrowed
read-only: it never signs in or renews it.

Local only: it listens on 127.0.0.1, rejects other Host headers (DNS rebinding), and every change
(POST) needs the token printed into the page at start, which another website can't read or send.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from datetime import time as time_of
from pathlib import Path
from zoneinfo import ZoneInfo

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from starlette.concurrency import run_in_threadpool

from .. import alerts as alerting
from .. import chartdata, explain, formations, optionflow, outlook
from ..config import Config, ScanConfig
from ..features import Bar
from ..journal import Journal
from ..livelist import LiveList
from ..overrides import NOT_HERE, Overrides
from ..patterns import LABELS
from ..risk import KillSwitch
from ..scanner import market_hours, next_scan_start, scan_hours, session_at
from ..studies import catalog as study_catalog
from ..trendlines import TICKER as LINE_TICKER
from ..guard import Guard
from ..charting import resample_minutes
from ..market import around_the_clock
from .. import linekeeper
from ..coach import Coach
from .. import insiders, psychology
from .. import desk as desk_mod
from ..daytrader import DayTrader, Refused
from ..trendlines import Drawings
from ..watchlists import Watchlists

STATIC = Path(__file__).parent / "static"


class VersionedStaticFiles(StaticFiles):
    """Cache assets with a page-generated version URL for a year."""

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200 and any(part.startswith(b"v=") for part in scope.get("query_string", b"").split(b"&")):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Commands the page can run, as `python -m paperbot <args>`. Nothing else can be run.
COMMANDS = {
    "status": {"args": ["status"], "label": "Status", "about": "Equity, positions and halt state (Alpaca paper)"},
    "report": {"args": ["report"], "label": "Report", "about": "Closed trades, win rate, expectancy, profit factor"},
    "replay": {"args": ["replay"], "label": "Replay a day", "about": "A day's decisions, orders, fills and alerts",
               "date": True},
    "check-config": {"args": ["check-config"], "label": "Check config", "about": "Every parameter, what it implies, warnings"},
    "profiles": {"args": ["profiles"], "label": "Profiles", "about": "The trading profiles side by side"},
    "preflight": {"args": ["preflight"], "label": "Preflight", "about": "Pre-open checklist: broker, account, clock, AI, config"},
    "simulate-exits": {"args": ["simulate-exits"], "label": "Simulate exits",
                       "about": "Exit settings compared on historical option prices (read-only)"},
    "tl-sim": {"args": ["tl-sim"], "label": "Trend line backtest",
               "about": "The trend line strategy on the last 40 days of SPY 1-minute candles with 0DTE option prices (read-only)"},
    "rehearse": {"args": ["rehearse"], "label": "Rehearse", "about": "One full cycle on real data and the AI; never trades (uses AI tokens)"},
    "scan": {"args": ["scan", "--no-alerts", "--catch-up"], "label": "Scan now",
             "about": "Every signal since the open on your Robinhood positions; print only (read-only)"},
    "outlook": {"args": ["outlook"], "label": "Outlook now",
               "about": "The key support and the bullish and bearish scenarios, as the chart is now (read-only)"},
    "test-alert": {"args": ["test-alert"], "label": "Test alert", "about": "Send a test alert to your phone", "changes": True},
    "watch-once": {"args": ["watch-once"], "label": "Protection tick",
                   "about": "One pass of exits, stops and the loss limit; can close paper positions", "changes": True},
    "cycle": {"args": ["cycle"], "label": "Run one cycle",
              "about": "One AI decision cycle; can place paper orders", "changes": True},
    "flatten": {"args": ["flatten"], "label": "Flatten",
                "about": "Cancel all orders, close every paper position, halt for today", "changes": True},
}


def market_for(c: Config, held: dict = {}):  # noqa: B006 - one Market (and its cache) per process
    """Alpaca market data for the charts and alerts, made the first time it's needed."""
    if "market" not in held:
        from ..market import AlpacaMarket, Market

        night = None
        if os.environ.get("ROBINHOOD_MCP_URL"):
            from ..robinhood import RobinhoodMCP

            # the overnight (24-hour market) candles: the scanner's Robinhood sign-in, borrowed read-only, never renewed here
            night = RobinhoodMCP(os.environ["ROBINHOOD_MCP_URL"], c.scan.oauth_callback_port, borrow=True)
        held["market"] = Market(AlpacaMarket(os.environ.get("ALPACA_API_KEY", ""), os.environ.get("ALPACA_SECRET_KEY", "")), c.schedule.tz,
                                night_source=night)
    return held["market"]


# Run before the page's own scripts in the AI desk's copy of the Charts tab (/desk-charts): the Charts tab's saved layout
# and watchlist switch go under their own names (so changing charts in the AI desk leaves the Charts tab as you left it),
# desktop notifications are left to the main page (no second one for the same guard event), and only the Charts tab shows.
DESK_EMBED = """<script>
(function () {
  var MAP = { "ct-state-v1": "desk-ct-state-v1", "ct-watch-hidden": "desk-ct-watch-hidden" };
  var get = Storage.prototype.getItem, set = Storage.prototype.setItem, del = Storage.prototype.removeItem;
  Storage.prototype.getItem = function (k) { return get.call(this, MAP[k] || k); };
  Storage.prototype.setItem = function (k, v) { return set.call(this, MAP[k] || k, v); };
  Storage.prototype.removeItem = function (k) { return del.call(this, MAP[k] || k); };
  try {
    var N = function () {};
    N.permission = "denied";
    N.requestPermission = function () { return Promise.resolve("denied"); };
    window.Notification = N;
  } catch (e) { /* the main page still notifies */ }
  if (location.hash !== "#charts") history.replaceState(null, "", "#charts");
  window.addEventListener("hashchange", function () { if (location.hash !== "#charts") location.hash = "#charts"; });
  window.PAPERBOT_EMBED = "desk";
})();
</script>
<style>
  header.top, #report-alert { display: none !important; }  /* the main page shows these */
  main { padding: 6px 8px !important; max-width: none !important; margin: 0 !important; }
  main > .tab:not(#tab-charts) { display: none !important; }
</style>
"""


def create_app(config_path: Path, token: str | None = None, timeout: float = 300,
               hosts: tuple[str, ...] = ("127.0.0.1", "localhost"), market=None) -> Starlette:
    config_path = Path(config_path).resolve()
    token = token or secrets.token_urlsafe(24)

    def data(c: Config):
        return market if market is not None else market_for(c)

    def cfg() -> Config:
        return Config.load(config_path)  # read fresh: config.yaml may have been edited

    held_live: dict = {}  # the trend line sim's live view, for 10 seconds

    def overrides(c: Config) -> Overrides:
        return Overrides(c.log_dir / "settings.json", c.scan)

    def live_list(c: Config) -> LiveList:
        return LiveList(c.log_dir / c.scan.live_symbols_file, c.scan.live_symbols)

    def today(c: Config) -> date:
        return datetime.now(c.schedule.tz).date()

    def day_param(request: Request, c: Config) -> date:
        d = request.query_params.get("date") or ""
        return date.fromisoformat(d) if DATE.match(d) else today(c)

    def journal(c: Config) -> Journal:
        return Journal(c.log_dir, lambda: datetime.now(c.schedule.tz))

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def error(message: str, status: int = 400) -> JSONResponse:
        return JSONResponse({"error": message}, status_code=status)

    # --- page ---

    asset_version = {"fingerprint": None, "value": None}

    def version() -> str:
        """Changes whenever the page's files do: new URLs (no stale cache), and an open page reloads itself."""
        files = [path for path in sorted(STATIC.iterdir()) if path.is_file()]
        fingerprint = tuple((path.name, path.stat().st_mtime_ns, path.stat().st_size) for path in files)
        if fingerprint != asset_version["fingerprint"]:
            digest = hashlib.sha256()
            for path in files:
                digest.update(path.name.encode())
                digest.update(path.read_bytes())
            asset_version["fingerprint"] = fingerprint
            asset_version["value"] = digest.hexdigest()[:16]
        return asset_version["value"]

    async def index(request: Request) -> Response:
        html = (STATIC / "index.html").read_text().replace("{{TOKEN}}", token).replace("{{V}}", version())
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    async def desk_charts(request: Request) -> Response:
        """The Charts tab as it is, for the AI desk's Live charts frame (desk.js): the same page with DESK_EMBED run first,
        so it keeps its own layout and doesn't change the Charts tab's. No file of the Charts tab changes."""
        html = (STATIC / "index.html").read_text().replace("{{TOKEN}}", token).replace("{{V}}", version())
        return HTMLResponse(html.replace("<head>", "<head>" + DESK_EMBED, 1), headers={"Cache-Control": "no-store"})

    # --- scanner ---

    def scanner_state(c: Config) -> dict:
        path = c.log_dir / "scan_state.json"
        now = datetime.now(c.schedule.tz)
        try:
            state = json.loads(path.read_text())
        except (OSError, ValueError):
            return {"status": "off", "detail": "the live scanner hasn't written its state yet", "market_open": market_hours(now)}
        age = (now - datetime.fromisoformat(state["updated"])).total_seconds()
        sessions = state.get("sessions") or ["regular"]
        bar = state.get("bar_minutes", 5) * 60
        if scan_hours(now, sessions):
            expected = (state.get("tick_seconds") or 0) or bar
            status = "running" if age <= max(3 * expected, 90) else "stale"
        else:  # between sessions the scanner checks in once a candle
            status = "idle" if age <= 2 * bar + 120 else "stale"
            state["resumes"] = next_scan_start(now, sessions).isoformat()
        state |= {"status": status, "age_seconds": round(age), "market_open": market_hours(now)}
        return state

    async def state(request: Request) -> Response:
        return JSONResponse(scanner_state(cfg()))

    async def chart(request: Request) -> Response:
        """The 1-minute candles the live scanner keeps for the page's 1m charts."""
        if request.query_params.get("minutes", "1") != "1":
            return error("only 1-minute candles are kept beside the scanner's own")
        try:
            return JSONResponse(json.loads((cfg().log_dir / "scan_chart_1m.json").read_text()))
        except (OSError, ValueError):
            return JSONResponse({"updated": None, "bar_minutes": 1, "symbols": {}})

    def signal_rows(c: Config, day: date) -> list[dict]:
        quiet = set(overrides(c).scan().log_only_patterns)  # for entries written before the journal kept "weak"
        rows = []
        for e in journal(c).events(day):
            if e.get("event") == "chart_signal":
                rows.append({"ts": e["ts"], "time": e["bar_time"], "symbol": e["symbol"], "kind": e["kind"],
                             "label": LABELS.get(e["kind"], e["kind"]), "side": e["side"], "price": e["price"],
                             "detail": e.get("detail"), "level": e.get("level"), "held": e.get("held"),
                             "against": e.get("against_position"), "weak": bool(e.get("weak", e["kind"] in quiet)), "live": False,
                             "context": e.get("context"), "context_score": e.get("context_score"),
                             "conflict": e.get("conflict"), "flow": e.get("flow"), "flow_detail": e.get("flow_detail")})
            elif e.get("event") == "live_cross":
                rows.append({"ts": e["ts"], "time": e["ts"], "symbol": e["symbol"], "kind": "live_cross",
                             "label": f"LIVE {'above' if e['side'] == 'buy' else 'below'} {e['level']}",
                             "side": e["side"], "price": e["price"],
                             "detail": f"crossed the {e['level']} {e['level_price']:.2f} inside the forming candle",
                             "level": e["level"], "held": None, "against": e.get("against_position"),
                             "weak": bool(e.get("weak")), "live": True,
                             "flow": e.get("flow"), "flow_detail": e.get("flow_detail")})
        rows.sort(key=lambda r: r["ts"], reverse=True)
        return rows

    async def signals(request: Request) -> Response:
        c = cfg()
        return JSONResponse({"date": day_param(request, c).isoformat(), "signals": signal_rows(c, day_param(request, c))})

    def audit_state(c: Config) -> dict:
        """The signal audit's latest totals (signal_audit.py), and whether it's running."""
        now = datetime.now(c.schedule.tz)
        try:
            state = json.loads((c.log_dir / "audit_state.json").read_text())
            age = (now - datetime.fromisoformat(state["updated"])).total_seconds()
        except (OSError, ValueError, KeyError):
            return {"status": "off"}
        on = scan_hours(now, overrides(c).scan().sessions)
        return state | {"status": "idle" if not on else "running" if age <= 240 else "stale", "age_seconds": round(age)}

    async def audit(request: Request) -> Response:
        c = cfg()
        day = day_param(request, c)
        try:
            data = json.loads((c.log_dir / "audit" / f"{day.isoformat()}.json").read_text())
        except (OSError, ValueError):
            data = {"day": day.isoformat(), "updated": None, "records": [], "counts": {}, "table": [], "total": 0}
        days = sorted((p.stem for p in (c.log_dir / "audit").glob("*.json") if DATE.match(p.stem)), reverse=True)
        return JSONResponse(data | {"days": days, "status": audit_state(c)["status"] if day == today(c) else "past"})

    def reports(c: Config) -> list[dict]:
        out = []
        for path in outlook.saved(c.log_dir / "reports")[:60]:
            try:
                r = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            out.append({k: r.get(k) for k in ("id", "symbol", "at", "day", "title", "kind", "price", "bias")})
        return out

    async def report_list(request: Request) -> Response:
        return JSONResponse({"reports": reports(cfg())})

    async def report_view(request: Request) -> Response:
        """A report, and what price has done since: from the live scanner's candles on its own day, then as it was written down."""
        c = cfg()
        paths = {p.stem: p for p in outlook.saved(c.log_dir / "reports")}
        path = paths.get(request.path_params["id"])
        if path is None:
            return error("no such report", 404)
        r = json.loads(path.read_text())
        if not r.get("outcome"):
            view = (scanner_state(c).get("symbols") or {}).get(r["symbol"]) or {}
            tz = c.schedule.tz
            rows = [Bar(datetime.fromtimestamp(b[0], tz), *b[1:6]) for b in view.get("bars") or []]
            r["outcome"] = outlook.follow(r, rows)
        return JSONResponse(r)

    async def dates(request: Request) -> Response:
        c = cfg()
        days = sorted((p.stem for p in c.log_dir.glob("*.jsonl") if DATE.match(p.stem)), reverse=True)
        return JSONResponse({"dates": days, "today": today(c).isoformat()})

    async def live_symbols(request: Request) -> Response:
        c = cfg()
        lst = live_list(c)
        if request.method == "POST":
            data = await body(request)
            action, syms = data.get("action"), data.get("symbols") or []
            try:
                if action == "add":
                    lst.add(syms, "web")
                elif action == "remove":
                    lst.remove(syms, "web")
                elif action == "set":
                    lst.replace(syms, "web")
                elif action == "reset":
                    lst.reset()
                else:
                    return error("action must be add, remove, set or reset")
            except ValueError as e:
                return error(str(e))
        return JSONResponse(lst.info())

    # --- patterns and settings ---

    def pattern_rows(sc: ScanConfig) -> list[dict]:
        rows = []
        for group, kind, label in formations.catalog():
            state = ("off" if group not in sc.pattern_groups or kind in sc.disabled_patterns
                     else "log" if kind in sc.log_only_patterns else "alert")
            desc = formations.CANDLES.get(kind, ("", ""))[1]
            meaning, example = explain.EXPLAIN[kind]
            rows.append({"group": group, "kind": kind, "label": label, "state": state, "about": desc,
                         "meaning": meaning, "example": example})
        return rows

    async def patterns(request: Request) -> Response:
        c = cfg()
        ov = overrides(c)
        if request.method == "POST":
            data = await body(request)
            sc = ov.scan()
            groups, disabled, quiet = list(sc.pattern_groups), set(sc.disabled_patterns), set(sc.log_only_patterns)
            if "groups" in data:
                groups = [g for g in formations.GROUPS if g in (data["groups"] or [])]
            for kind, want in (data.get("set") or {}).items():
                if kind not in formations.LABELS or want not in ("alert", "log", "off"):
                    return error(f"unknown pattern or state: {kind}={want}")
                disabled.discard(kind)
                quiet.discard(kind)
                if want == "off":
                    disabled.add(kind)
                elif want == "log":
                    quiet.add(kind)
            try:
                ov.update({"pattern_groups": groups, "disabled_patterns": sorted(disabled),
                           "log_only_patterns": sorted(quiet)})
            except ValueError as e:
                return error(str(e))
        sc = ov.scan()
        return JSONResponse({"groups": list(formations.GROUPS), "on": list(sc.pattern_groups),
                             "patterns": pattern_rows(sc)})

    async def settings(request: Request) -> Response:
        c = cfg()
        ov = overrides(c)
        if request.method == "POST":
            data = await body(request)
            try:
                if data.get("reset"):
                    ov.reset(None if data["reset"] is True else list(data["reset"]))
                else:
                    ov.update(data.get("changes") or {})
            except ValueError as e:
                return error(str(e).split("\n For further information")[0], 422)
        schema = ScanConfig.model_json_schema()
        fields = {k: v for k, v in schema["properties"].items() if k not in NOT_HERE}
        return JSONResponse({"fields": fields, "defs": schema.get("$defs", {}),
                             "base": {k: v for k, v in c.scan.model_dump(mode="json").items() if k in fields},
                             "effective": {k: v for k, v in ov.scan().model_dump(mode="json").items() if k in fields},
                             **ov.info()})

    async def config_view(request: Request) -> Response:
        c = cfg()
        return JSONResponse({"path": str(config_path), "config": c.model_dump(mode="json")})

    # --- paper-trading bot ---

    def halts(c: Config) -> dict:
        ks = KillSwitch(c.log_dir)
        return {"manual": ks._read("HALT"), "all": ks.all_halted(), "day": ks._read(f"HALT_{today(c).isoformat()}")}

    async def killswitch(request: Request) -> Response:
        c = cfg()
        if request.method == "POST":
            action = (await body(request)).get("action")
            ks = KillSwitch(c.log_dir)
            if action == "halt":
                ks.halt("halted from the web page", scope="manual")
            elif action == "halt_all":
                ks.halt("halted everything from the web page", scope="all")
            elif action == "resume":
                ks.resume()
            else:
                return error("action must be halt, halt_all or resume")
        return JSONResponse(halts(c))

    async def journal_view(request: Request) -> Response:
        c = cfg()
        day = day_param(request, c)
        events = journal(c).events(day)
        counts: dict[str, int] = {}
        for e in events:
            counts[e.get("event", "?")] = counts.get(e.get("event", "?"), 0) + 1
        kind = request.query_params.get("event")
        rows = [e for e in events if not kind or e.get("event") == kind]
        return JSONResponse({"date": day.isoformat(), "counts": counts, "events": rows[-2000:][::-1]})

    async def commands(request: Request) -> Response:
        return JSONResponse([{"name": k, "label": v["label"], "about": v["about"], "changes": v.get("changes", False),
                              "date": v.get("date", False)} for k, v in COMMANDS.items()])

    def run_command(name: str, day: str | None) -> dict:
        spec = COMMANDS[name]
        args = list(spec["args"]) + (["--date", day] if spec.get("date") and day else [])
        cmd = [sys.executable, "-m", "paperbot", "--config", str(config_path), *args]
        started = time.monotonic()
        try:
            out = subprocess.run(cmd, cwd=config_path.parent, capture_output=True, text=True, timeout=timeout, check=False,
                                 env=os.environ | {"PYTHONUNBUFFERED": "1"})
            code, text = out.returncode, out.stdout + (("\n" + out.stderr) if out.stderr.strip() else "")
        except subprocess.TimeoutExpired as e:
            code, text = -1, f"{e.stdout or ''}\n(stopped after {timeout:.0f} s)"
        return {"command": "paperbot " + " ".join(args), "code": code, "output": text,
                "seconds": round(time.monotonic() - started, 1)}

    def run(request: Request) -> Response:  # sync: Starlette runs it in a thread, so a slow command blocks nothing
        name = request.path_params["name"]
        if name not in COMMANDS:
            return error(f"no such command: {name}", 404)
        day = request.query_params.get("date")
        if day and not DATE.match(day):
            return error("date must be YYYY-MM-DD")
        return JSONResponse(run_command(name, day))

    def status_snapshot(c: Config, now: datetime | None = None) -> dict:
        now = now or datetime.now(c.schedule.tz)
        scanner = scanner_state(c)
        return {"version": version(), "now": now.isoformat(), "market_open": market_hours(now),
                "session": session_at(now), "scanner": scanner, "live_symbols": live_list(c).info(), "halts": halts(c),
                "report": next((r for r in reports(c) if r["kind"] == "morning" and r["day"] == now.date().isoformat()), None),
                "audit": {k: v for k, v in audit_state(c).items() if k in ("status", "age_seconds", "updated", "day", "total", "counts")}}

    def page_snapshot(c: Config) -> dict:
        now = datetime.now(c.schedule.tz)
        day = now.date()
        sigs = signal_rows(c, day)
        overview = status_snapshot(c, now)
        overview.update({"signals_today": len(sigs), "against_today": sum(1 for s in sigs if s["against"])})
        return {"overview": overview, "state": overview["scanner"], "signals": {"date": day.isoformat(), "signals": sigs}}

    async def overview(request: Request) -> Response:
        return JSONResponse(page_snapshot(cfg())["overview"])

    async def status(request: Request) -> Response:
        return JSONResponse(status_snapshot(cfg()))

    async def dashboard(request: Request) -> Response:
        return JSONResponse(page_snapshot(cfg()))

    # --- guard: a token on every change, local hosts only ---

    class TokenGuard:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
                headers = dict(scope["headers"])
                sent = headers.get(b"x-paperbot-token", b"").decode()
                if not secrets.compare_digest(sent, token):
                    await JSONResponse({"error": "missing or wrong token; reload the page"}, status_code=403)(scope, receive, send)
                    return
            await self.app(scope, receive, send)

    async def token_view(request: Request) -> Response:
        """The current token, for a page loaded before the server restarted. Only this page's own origin can
        read it (no CORS headers, and other Host names are refused), the same as the token in the page."""
        return JSONResponse({"token": token}, headers={"Cache-Control": "no-store"})

    glossary = explain.glossary()

    async def glossary_view(request: Request) -> Response:
        """What every signal kind means, with an example, for the chart and list tooltips."""
        return JSONResponse(glossary)

    # --- the Charts tab: candles, indicators, watchlists and alerts (Alpaca market data, read-only) ---

    def watchlists(c: Config) -> Watchlists:
        return Watchlists(c.log_dir / "watchlists.json", live_list(c).info().get("symbols") or ["SPY"])

    async def chart_data(request: Request) -> Response:
        c = cfg()
        try:
            req = chartdata.ChartRequest.from_json(await body(request))
            lines = drawings(c).get(req.symbol) if LINE_TICKER.match(req.symbol) else []
            flow = None
            if req.option_flow:
                try:
                    flow = optionflow.flow_for(c.schedule.tz, c.log_dir / "optionflow")
                except ValueError:  # no Alpaca keys: the chart says so
                    pass
            result = await run_in_threadpool(chartdata.build, data(c), c.scan, c.schedule.tz, req, datetime.now(c.schedule.tz), lines,
                                             flow)
        except ValueError as e:
            return error(str(e))
        except Exception as e:  # the data source: keys, network, a ticker it doesn't have
            return error(f"couldn't load the chart's data: {e}", 502)
        if request.query_params.get("format") == "csv":
            name = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{req.symbol}_{result['tf']}_{result['type']}") + ".csv"
            return Response(chartdata.csv_for(result, c.schedule.tz), media_type="text/csv",
                            headers={"Content-Disposition": f'attachment; filename="{name}"'})
        return JSONResponse(result)

    def drawings(c: Config) -> Drawings:
        return Drawings(c.log_dir / "drawings.json")

    async def drawings_view(request: Request) -> Response:
        """A symbol's drawn lines: GET ?symbol=SPY, or POST {symbol, drawings, auto_seen} to replace them. `auto_seen` is
        the 1-minute line keeper's lines as the page last loaded them, so a stale copy doesn't undo the keeper's newest
        (paperbot/linekeeper.py merge_page_save)."""
        c = cfg()
        if request.method == "POST":
            d = await body(request)
            try:
                sym, posted = str(d.get("symbol") or ""), d.get("drawings")
                with linekeeper.lock:
                    if isinstance(posted, list) and LINE_TICKER.match(sym.strip().upper()):
                        seen = d.get("auto_seen")
                        posted = linekeeper.merge_page_save(drawings(c).get(sym), [x for x in posted if isinstance(x, dict)],
                                                            seen if isinstance(seen, dict) else None)
                    saved = drawings(c).save(sym, posted, c.schedule.tz)
            except ValueError as e:
                return error(str(e))
            return JSONResponse({"symbol": str(d.get("symbol")).upper(), "drawings": saved})
        sym = (request.query_params.get("symbol") or "").upper()
        return JSONResponse({"symbol": sym, "drawings": drawings(c).get(sym) if sym else []})

    async def coach_view(request: Request) -> Response:
        """The AI's latest read on each symbol you hold now (paperbot/coach.py). Reads of symbols you no longer hold stay
        in logs/coach.json but aren't sent: a page used to compare them on every poll (a Nov 30 AVGO read popped up on
        Dec 13). A hold-off message whose retry time has passed isn't sent either ("today's allowance is used up" from
        Friday, shown on Sunday)."""
        c = cfg()
        data = Coach(c.log_dir).load()
        held = {p.get("symbol") for p in Guard(c.log_dir).load().get("positions") or []}
        data["symbols"] = {k: v for k, v in (data.get("symbols") or {}).items() if k in held}
        at = data.get("retry_at")
        try:
            if data.get("status") and at and datetime.now(c.schedule.tz) >= datetime.fromisoformat(at):
                data["status"] = None
        except ValueError:
            pass
        return JSONResponse(data)

    async def guard_view(request: Request) -> Response:
        """The position guard: each position's line under it and ahead of it, and what broke (paperbot/guard.py)."""
        g = Guard(cfg().log_dir).load()
        g.pop("seen", None)
        return JSONResponse(g)

    async def tlsim_summary(request: Request) -> Response:
        """The trend line strategy's backtest (paperbot/tlsim.py, `paperbot tl-sim`): each strategy's totals and days."""
        try:
            return JSONResponse(json.loads((cfg().log_dir / "tlsim" / "summary.json").read_text()) | {"ready": True})
        except (OSError, ValueError):
            return JSONResponse({"ready": False})

    async def tlsim_day(request: Request) -> Response:
        """One past day of the backtest: its candles, the lines as they were drawn, the signals and the trades."""
        from .. import tlsim

        day, tf = request.query_params.get("date", ""), request.query_params.get("tf", "1m")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or tf not in tlsim.TFS:
            return error("date must be YYYY-MM-DD and tf one of 1m, 5m, 1h, 4h")
        try:
            return JSONResponse(json.loads((cfg().log_dir / "tlsim" / "days" / tlsim.day_file(date.fromisoformat(day), tf)).read_text()))
        except (OSError, ValueError):
            return error(f"no backtest for {day}: run it from the Paper bot tab (Trend line backtest)", 404)

    async def tlsim_live(request: Request) -> Response:
        """Today's session so far: the lines and signals from its candles, and the paper trades taken live."""
        from .. import tlsim

        c = cfg()
        now = datetime.now(c.schedule.tz)
        tf = request.query_params.get("tf", "1m")
        if tf not in tlsim.TFS:
            return error("tf must be 1m, 5m, 1h or 4h")
        hit = held_live.get(tf)
        if hit and (now - hit[0]).total_seconds() < 10:
            return JSONResponse(hit[1])
        close = await run_in_threadpool(today_close, now)
        if close is None:
            return JSONResponse({"date": None, "live": True, "closed": True, "tf": tf})
        bars, _ = await run_in_threadpool(data(c).minutes, "SPY", tlsim.TFS[tf][1] + 1)
        view = await run_in_threadpool(tlsim.live_view, c.log_dir / "tlsim", tlsim.live_bars(bars, close.time(), now, tf),
                                       close.time(), tlsim.Params(), tf)
        view["close"] = f"{close:%H:%M}"
        held_live[tf] = (now, view)
        return JSONResponse(view)

    async def tlsim_price(request: Request) -> Response:
        """Manual mode: the price of a trade you place on the replay (paperbot/tlsim.py manual_price). Read-only: nothing
        is ordered. Today (live) it's the option's quote now: the ask to buy, the bid to sell."""
        from .. import tlsim

        q = request.query_params
        try:
            day, tf, t = date.fromisoformat(q.get("date", "")), q.get("tf", "1m"), int(q.get("t", ""))
            right, kind, spy = q.get("right", ""), q.get("kind", ""), float(q.get("spy", ""))
            level = float(q["level"]) if q.get("level") else None
            strike = int(q["strike"]) if q.get("strike") else None
        except (ValueError, TypeError):
            return error("date, tf, t, right, kind and spy are needed")
        if tf not in tlsim.TFS or right not in ("C", "P") or kind not in ("entry", "exit"):
            return error("tf 1m/5m/1h/4h, right C or P, kind entry or exit")
        c = cfg()
        now = datetime.now(c.schedule.tz)
        if day == now.date():
            sym = tlsim.option_symbol(day, right, strike if strike is not None else round(spy))
            quote = await run_in_threadpool(option_quote, sym)
            px = None if quote is None else (quote[1] if kind == "entry" else quote[0])
            return JSONResponse({"symbol": sym, "strike": int(sym[-8:]) // 1000, "right": right,
                                 "price": round(px, 2) if px is not None else None, "live": True})
        close = await run_in_threadpool(session_close_on, day)
        if close is None:
            return error(f"the market was closed on {day}")
        if "data" not in held_live:
            held_live["data"] = tlsim.Data(os.environ.get("ALPACA_API_KEY", ""), os.environ.get("ALPACA_SECRET_KEY", ""),
                                           c.log_dir / "tlsim" / "cache")
        try:
            got = await run_in_threadpool(tlsim.manual_price, held_live["data"], day, close, tf, t, right, spy, kind, level, strike)
        except Exception as e:
            return error(f"couldn't price it: {e}")
        return JSONResponse(got)

    async def studies_view(request: Request) -> Response:
        return JSONResponse({"studies": study_catalog()})

    async def watchlists_view(request: Request) -> Response:
        c = cfg()
        w = watchlists(c)
        if request.method == "POST":
            try:
                return JSONResponse(w.save(await body(request)))
            except ValueError as e:
                return error(str(e))
        return JSONResponse(w.load())

    async def quotes(request: Request) -> Response:
        c = cfg()
        syms = [str(s).strip().upper() for s in ((await body(request)).get("symbols") or [])][:100]

        def look() -> list[dict]:
            out = []
            for s in syms:
                try:
                    last, prev = data(c).last_price(s)
                except Exception:
                    last, prev = None, None
                out.append({"symbol": s, "last": last, "prev": prev,
                            "change": None if last is None or not prev else last - prev,
                            "pct": None if last is None or not prev else (last / prev - 1) * 100})
            return out

        return JSONResponse({"quotes": await run_in_threadpool(look)})

    def alert_store(c: Config) -> alerting.AlertStore:
        return alerting.AlertStore(c.log_dir)

    def alert_rows(c: Config) -> list[dict]:
        rows = []
        for a in alert_store(c).load():
            try:
                rows.append(a | {"description": alerting.describe(a)})
            except (KeyError, TypeError, ValueError):
                rows.append(a | {"description": "this alert can't be read"})
        return rows

    async def alerts_view(request: Request) -> Response:
        c = cfg()
        store = alert_store(c)
        if request.method == "POST":
            try:
                a = alerting.validate(await body(request), watchlists(c).by_name())
                store.add(a, datetime.now(c.schedule.tz))
            except ValueError as e:
                return error(str(e))
        since = request.query_params.get("since") or ""
        events = [e for e in store.events() if not since or e["at"] > since]
        night = any(a.get("session") == "24h" and a.get("status") == "active" for a in store.load())
        return JSONResponse({"alerts": alert_rows(c), "events": events, "ops": alerting.OPS, "triggers": alerting.TRIGGERS,
                             "checking": alerting.checking_hours(datetime.now(c.schedule.tz), night), "overnight": night})

    async def alert_change(request: Request) -> Response:
        c = cfg()
        store = alert_store(c)
        aid, d = request.path_params["id"], await body(request)
        try:
            if d.get("action") == "delete":
                store.remove(aid)
            elif d.get("action") == "edit":
                store.update(aid, {"alert": alerting.validate(d.get("alert") or {}, watchlists(c).by_name()), "status": "active"},
                             datetime.now(c.schedule.tz))
            elif d.get("action") in ("pause", "resume"):
                store.update(aid, {"status": "paused" if d["action"] == "pause" else "active"}, datetime.now(c.schedule.tz))
            else:
                return error("action must be delete, edit, pause or resume")
        except KeyError:
            return error("there's no such alert", 404)
        except ValueError as e:
            return error(str(e))
        return JSONResponse({"alerts": alert_rows(c)})

    # --- the Day Trader tab: the day-trader-skill tools in .claude/skills (never trader-broker; nothing places orders) ---

    trader = DayTrader(config_path.parent)

    def dt_call(fn, *a):
        try:
            return JSONResponse(fn(*a))
        except Refused as e:
            return error(str(e))
        except KeyError:
            return error("not found (the server may have restarted since)", 404)

    async def dt_body(request: Request) -> dict:
        try:
            body = await request.json()
        except ValueError:
            body = None
        return body if isinstance(body, dict) else {}

    def dt_overview(request: Request) -> Response:  # sync: reading the scripts' options runs a process once each
        return JSONResponse({"skills": trader.skills(), "config": trader.config(), "files": trader.files(),
                             "runs": trader.runs()})

    async def dt_preview(request: Request) -> Response:
        b = await dt_body(request)
        return await run_in_threadpool(dt_call, lambda: {"shown": trader.shown(
            str(b.get("skill")), trader.argv(str(b.get("skill")), b.get("command"), b.get("values") or {}))})

    async def dt_start(request: Request) -> Response:
        b = await dt_body(request)
        values = b.get("values") or {}
        if not isinstance(values, dict):
            return error("values must be an object")
        return await run_in_threadpool(dt_call, trader.start, str(b.get("skill")), b.get("command"), values)

    async def dt_runs(request: Request) -> Response:
        return JSONResponse(trader.runs())

    async def dt_run(request: Request) -> Response:
        try:
            run_id, since = int(request.path_params["id"]), int(request.query_params.get("since", 0))
        except ValueError:
            return error("bad run id")
        return dt_call(trader.run_output, run_id, max(0, since))

    async def dt_stop(request: Request) -> Response:
        try:
            run_id = int(request.path_params["id"])
        except ValueError:
            return error("bad run id")
        return await run_in_threadpool(dt_call, trader.stop, run_id)

    async def dt_file(request: Request) -> Response:
        return dt_call(trader.read_file, request.query_params.get("path", ""))

    async def dt_config(request: Request) -> Response:
        if request.method == "GET":
            return JSONResponse(trader.config())
        b = await dt_body(request)
        return dt_call(trader.save_config, b.get("values") if isinstance(b.get("values"), dict) else {})

    # --- the Market psychology tab: what traders online are saying, read twice a day (paperbot/psychology.py) ---

    def psy_store() -> psychology.Store:
        return psychology.Store(cfg().log_dir)

    async def psy_view(request: Request) -> Response:
        c = cfg()
        return JSONResponse(await run_in_threadpool(psychology.view, psychology.Store(c.log_dir), c,
                                                    datetime.now(timezone.utc)))

    async def psy_refresh(request: Request) -> Response:
        c = cfg()
        if not psychology.start(c, config_path.parent, psychology.Store(c.log_dir)):
            return error("a read is already going")
        return JSONResponse({"started": True})

    async def psy_paste(request: Request) -> Response:
        b = await dt_body(request)
        try:
            p = await run_in_threadpool(psy_store().add_paste, str(b.get("source") or ""), str(b.get("text") or ""),
                                        datetime.now(timezone.utc))
        except ValueError as e:
            return error(str(e))
        return JSONResponse(p)

    async def psy_paste_delete(request: Request) -> Response:
        if not psy_store().delete_paste(request.path_params["id"]):
            return error("not found", 404)
        return JSONResponse({"deleted": True})

    # --- the Insider sells tab: SEC Form 4 sales and purchases by filing day (paperbot/insiders.py) ---

    def ins_reader() -> insiders.Insiders:
        return insiders.insiders_for(cfg().log_dir / "insiders")

    def ins_day(raw) -> date | None:
        try:
            d = date.fromisoformat(str(raw))
        except ValueError:
            return None
        return d if d.isoformat() in insiders.days(datetime.now(insiders.EASTERN), 30) else None

    async def ins_view(request: Request) -> Response:
        now = datetime.now(insiders.EASTERN)
        offered = insiders.days(now)
        day = ins_day(request.query_params.get("day") or offered[0])
        if day is None:
            return error("pick one of the last 30 weekdays")
        it = ins_reader()
        out = await run_in_threadpool(it.view, day)
        out["days"] = [{"day": d, **insiders.brief(it.stored(date.fromisoformat(d)))} for d in offered]
        out["agent_set"] = bool(os.environ.get("SEC_USER_AGENT"))
        return JSONResponse(out)

    async def ins_refresh(request: Request) -> Response:
        b = await dt_body(request)
        day = ins_day(b.get("day"))
        if day is None:
            return error("pick one of the last 30 weekdays")
        it = ins_reader()
        if it.busy(day):
            return error("that day is being read")
        if it.stored(day).get("complete"):
            return error("that day is read in full (EDGAR has closed for it)")
        it.read(day, force=True)
        return JSONResponse({"started": True})

    # --- the AI desk tab: timeframe alignment and the LangGraph trade plan (paperbot/desk.py, paperbot/agents/).
    # A separate tab: it reads the same candles, lines and positions as the others and changes none of them. ---

    desk_held: dict = {}

    def desk_runner():
        if "runner" not in desk_held:
            from ..agents.ask import make_ask
            from ..agents.runner import DeskRunner

            def price_now(sym: str) -> float:
                return market_for(cfg()).minutes(sym, 1)[0][-1].c

            desk_held["runner"] = DeskRunner(desk_mod.Desk(cfg().log_dir), lambda: make_ask(cfg(), config_path.parent),
                                             price_now, lambda: datetime.now(cfg().schedule.tz))
        return desk_held["runner"]

    def desk_snapshot(symbol: str, mode: str, fresh: bool = False, charts: bool = False) -> dict:
        c = cfg()
        return desk_runner().desk.snapshot(market_for(c), symbol, mode, datetime.now(c.schedule.tz), c.scan,
                                           Drawings(c.log_dir / "drawings.json").get(symbol), fresh, charts)

    def desk_args(q) -> tuple[str, str, str]:
        sym = str(q.get("symbol") or "SPY").strip().upper()
        mode = str(q.get("mode") or "day")
        direction = str(q.get("direction") or "either")
        if not LINE_TICKER.fullmatch(sym):
            raise ValueError("that isn't a ticker")
        if mode not in desk_mod.MODES:
            raise ValueError("mode must be day or swing")
        if direction not in ("up", "down", "either"):
            raise ValueError("direction must be up, down or either")
        return sym, mode, direction

    async def desk_view(request: Request) -> Response:
        try:
            sym, mode, _ = desk_args(request.query_params)
        except ValueError as e:
            return error(str(e))
        try:
            snap = await run_in_threadpool(desk_snapshot, sym, mode, False, request.query_params.get("charts") == "1")
        except Exception as e:
            return error(f"couldn't read {sym}: {e}", 502)
        c = cfg()
        held = [p["symbol"] for p in desk_mod.positions(c.log_dir)]
        listed = [s for v in watchlists(c).by_name().values() for s in v]
        return JSONResponse({"snapshot": snap, "symbols": list(dict.fromkeys([*held, *listed, "SPY", "QQQ"])),
                             "modes": {k: v["label"] for k, v in desk_mod.MODES.items()}, "runs": desk_runner().list()})

    async def desk_positions(request: Request) -> Response:
        mode = request.query_params.get("mode") or "day"
        if mode not in desk_mod.MODES:
            return error("mode must be day or swing")
        from .. import desk_watch as dw

        c = cfg()
        out = []
        for p in dw.fresh_positions(c.log_dir, datetime.now(c.schedule.tz))[0]:  # not ones from a guard that stopped
            try:
                snap = await run_in_threadpool(desk_snapshot, p["symbol"], mode)
                out.append({**p, "price": snap["price"], "alignment": snap["alignment"][p["direction"]]})
            except Exception as e:
                out.append({**p, "error": str(e)})
        return JSONResponse({"positions": out})

    async def desk_plan(request: Request) -> Response:
        b = await dt_body(request)
        try:
            sym, mode, direction = desk_args(b)
        except ValueError as e:
            return error(str(e))
        try:
            snap = await run_in_threadpool(desk_snapshot, sym, mode, True)
        except Exception as e:
            return error(f"couldn't read {sym}: {e}", 502)
        return JSONResponse({"id": desk_runner().start(snap, direction)})

    async def desk_runs(request: Request) -> Response:
        return JSONResponse({"runs": desk_runner().list(), "decisions": desk_runner().desk.decisions(20)})

    async def desk_watch(request: Request) -> Response:
        """The background watch (paperbot/desk_watch.py): GET its state, alerts and plans; POST {enabled, ai} to switch it."""
        from .. import desk_watch as dw

        w = dw.Watch(cfg().log_dir)
        if request.method == "POST":
            b = await dt_body(request)
            w.set(**{k: b[k] for k in ("enabled", "ai") if k in b})
        data = w.load()
        return JSONResponse({"settings": w.settings(), "checked": data.get("checked"), "positions": data.get("positions") or {},
                             "ai": data.get("ai") or {}, "log": w.log(30)[::-1], "plans": w.desk.plans()[::-1][:20],
                             "every_minutes": dw.WATCH_MINUTES, "ai_daily": dw.AI_DAILY})

    async def desk_audit(request: Request) -> Response:
        """The AI signal check (paperbot/ai_audit.py): GET its switches, today's use, the run going and today's results
        (?symbol= to show one); POST {enabled, symbols, tfs} to change the switches."""
        from .. import ai_audit as aa

        c = cfg()
        a = aa.Audit(c.log_dir)
        if request.method == "POST":
            b = await dt_body(request)
            a.set(**{k: b[k] for k in ("enabled", "symbols", "tfs") if k in b})
        today = datetime.now(c.schedule.tz).date()
        sym = str(request.query_params.get("symbol") or "").upper()
        rows = [r for r in a.results(today, 2000) if not sym or r.get("symbol") == sym][::-1]
        use = a.day(today)
        return JSONResponse({"settings": a.settings(), "use": {"calls": use["calls"], "tokens": use["tokens"], "checked": len(use.get("seen") or [])},
                             "limits": {"calls": aa.DAILY_CALLS, "tokens": aa.DAILY_TOKENS}, "every_minutes": aa.EVERY_MINUTES,
                             "tfs": list(aa.TFS), "state": {k: v for k, v in aa.STATE.items() if k != "started"},
                             "results": rows[:400], "total": len(rows)})

    async def desk_audit_run(request: Request) -> Response:
        """Check one symbol's labels now, in the background (refused while a check is going)."""
        from .. import ai_audit as aa

        b = await dt_body(request)
        sym = str(b.get("symbol") or "SPY").strip().upper()
        if not LINE_TICKER.fullmatch(sym):
            return error("that isn't a ticker")
        tfs = [t for t in (b.get("tfs") or aa.TFS) if t in aa.TFS] or list(aa.TFS)
        if aa.STATE.get("running"):
            return error("a check is already going; it says how far it has got", 409)
        c = cfg()
        lines = Drawings(c.log_dir / "drawings.json")
        ask = aa.make_ask(Path(config_path).parent)
        threading.Thread(target=aa.run_symbols, daemon=True,
                         args=(market_for(c), c.scan, c.schedule.tz, c.log_dir, ask, [sym], tfs, datetime.now(c.schedule.tz), lines.get)).start()
        return JSONResponse({"started": True, "symbol": sym, "tfs": tfs})

    async def desk_decide(request: Request) -> Response:
        b = await dt_body(request)
        try:
            got = await run_in_threadpool(desk_runner().decide, str(b.get("id") or ""), str(b.get("choice") or ""))
        except ValueError as e:
            return error(str(e))
        return JSONResponse({"decision": got})

    routes = [
        Route("/", index),
        Route("/desk-charts", desk_charts),
        Route("/api/desk", desk_view),
        Route("/api/desk/positions", desk_positions),
        Route("/api/desk/plan", desk_plan, methods=["POST"]),
        Route("/api/desk/runs", desk_runs),
        Route("/api/desk/decide", desk_decide, methods=["POST"]),
        Route("/api/desk/watch", desk_watch, methods=["GET", "POST"]),
        Route("/api/desk/audit", desk_audit, methods=["GET", "POST"]),
        Route("/api/desk/audit/run", desk_audit_run, methods=["POST"]),
        Route("/api/insiders", ins_view),
        Route("/api/insiders/refresh", ins_refresh, methods=["POST"]),
        Route("/api/psychology", psy_view),
        Route("/api/psychology/refresh", psy_refresh, methods=["POST"]),
        Route("/api/psychology/paste", psy_paste, methods=["POST"]),
        Route("/api/psychology/paste/{id}/delete", psy_paste_delete, methods=["POST"]),
        Route("/api/daytrader", dt_overview),
        Route("/api/daytrader/preview", dt_preview, methods=["POST"]),
        Route("/api/daytrader/run", dt_start, methods=["POST"]),
        Route("/api/daytrader/runs", dt_runs),
        Route("/api/daytrader/runs/{id}", dt_run),
        Route("/api/daytrader/runs/{id}/stop", dt_stop, methods=["POST"]),
        Route("/api/daytrader/file", dt_file),
        Route("/api/daytrader/config", dt_config, methods=["GET", "POST"]),
        Route("/api/token", token_view),
        Route("/api/glossary", glossary_view),
        Route("/api/overview", overview),
        Route("/api/status", status),
        Route("/api/dashboard", dashboard),
        Route("/api/state", state),
        Route("/api/chart", chart),
        Route("/api/signals", signals),
        Route("/api/audit", audit),
        Route("/api/reports", report_list),
        Route("/api/reports/{id}", report_view),
        Route("/api/dates", dates),
        Route("/api/live-symbols", live_symbols, methods=["GET", "POST"]),
        Route("/api/patterns", patterns, methods=["GET", "POST"]),
        Route("/api/settings", settings, methods=["GET", "POST"]),
        Route("/api/config", config_view),
        Route("/api/killswitch", killswitch, methods=["GET", "POST"]),
        Route("/api/journal", journal_view),
        Route("/api/commands", commands),
        Route("/api/commands/{name}", run, methods=["POST"]),
        Route("/api/chart-data", chart_data, methods=["POST"]),
        Route("/api/studies", studies_view),
        Route("/api/guard", guard_view),
        Route("/api/tlsim", tlsim_summary),
        Route("/api/tlsim/day", tlsim_day),
        Route("/api/tlsim/live", tlsim_live),
        Route("/api/tlsim/price", tlsim_price),
        Route("/api/coach", coach_view),
        Route("/api/drawings", drawings_view, methods=["GET", "POST"]),
        Route("/api/watchlists", watchlists_view, methods=["GET", "POST"]),
        Route("/api/quotes", quotes, methods=["POST"]),
        Route("/api/alerts", alerts_view, methods=["GET", "POST"]),
        Route("/api/alerts/{id}", alert_change, methods=["POST"]),
        Mount("/static", VersionedStaticFiles(directory=STATIC), name="static"),
    ]
    app = Starlette(routes=routes, middleware=[
        Middleware(TrustedHostMiddleware, allowed_hosts=list(hosts)),
        Middleware(TokenGuard),
    ])
    app.state.token = token
    return app


def report_due(c: Config, now: datetime) -> bool:
    """Whether today's morning report should be made: from its time on, on a weekday, until it's there."""
    r = c.daily_report
    local = now.astimezone(ZoneInfo(r.timezone))
    if not r.enabled or local.weekday() >= 5 or not r.at <= local.time() < r.until:
        return False
    day = now.astimezone(c.schedule.tz).date().isoformat()
    for path in outlook.saved(c.log_dir / "reports"):
        if not path.stem.startswith(day):
            break  # newest first
        try:
            if json.loads(path.read_text()).get("kind") == "morning":
                return False
        except (OSError, ValueError):
            continue
    return True


def morning_reports(config_path: Path, run=subprocess.run, sleep=time.sleep, now=lambda: datetime.now().astimezone()) -> None:
    """Make each day's report at its time, in its own process. A failure is tried again after 5 minutes; a day without trading isn't."""
    given_up: date | None = None
    while True:
        try:
            c = Config.load(config_path)
            at = now()
            if at.date() != given_up and report_due(c, at):
                out = run([sys.executable, "-m", "paperbot", "--config", str(config_path), "outlook", "--morning"], cwd=config_path.parent,
                          capture_output=True, text=True, timeout=300, check=False)
                print(f"{at:%H:%M} morning report: " + (out.stdout.splitlines()[0] if out.returncode == 0 and out.stdout else
                                                         (out.stdout + out.stderr).strip()[-300:]), flush=True)
                if out.returncode == 3:
                    given_up = at.date()
                elif out.returncode:
                    sleep(270)
        except Exception as e:  # nothing here may stop the page
            print(f"morning report failed: {e!r}", flush=True)
        sleep(30)


# sessions of 1-minute candles the 5m, 1h and 4h line keepers look at, as regular-hours candles (234 / 182 / 60)
KEEPER_SESSIONS = {"5m": 3, "1h": 26, "4h": 30}


def live_minutes(market, symbol: str, now: datetime) -> list:
    """The 1-minute candles the position guard, the line keeper and the AI read judge: the whole market's from 4:00 to
    20:00 on weekdays (as the Extended chart shows them) and, with Robinhood connected, its 24-hour market overnight
    (market.around_the_clock). Before 2026-11-28 they read Robinhood's candles in the daytime too, which can close cents
    away from the tape."""
    if market.night_source is not None:
        return around_the_clock(market, symbol, 1, 1, now)[0]
    return market.minutes(symbol, 1)[0]


def today_close(now: datetime, held: dict = {}) -> datetime | None:  # noqa: B006 - one lookup per day per process
    """Today's close from Alpaca's exchange calendar (13:00 on half days), looked up once a day; None if the market is
    closed today or the calendar can't be reached (tried again after 5 minutes)."""
    if held.get("day") == now.date():
        return held["close"]
    if held.get("retry") and now < held["retry"]:
        return None
    try:
        from ..broker import AlpacaPaperBroker

        if "broker" not in held:  # paper only (it refuses live keys); used here for the calendar alone
            held["broker"] = AlpacaPaperBroker(os.environ.get("ALPACA_API_KEY", ""), os.environ.get("ALPACA_SECRET_KEY", ""))
        t = held["broker"].session_close(now.date())
    except Exception as e:
        print(f"exchange calendar failed: {e!r}", flush=True)
        held["retry"] = now + timedelta(minutes=5)
        return None
    held.update(day=now.date(), close=datetime.combine(now.date(), t, tzinfo=now.tzinfo) if t else None, retry=None)
    return held["close"]


def option_quote(sym: str, held: dict = {}):  # noqa: B006 - one client per process
    """An option's latest quote (Alpaca's indicative feed): (bid, ask), or None."""
    from alpaca.data.enums import OptionsFeed
    from alpaca.data.historical.option import OptionHistoricalDataClient
    from alpaca.data.requests import OptionLatestQuoteRequest

    try:
        if "client" not in held:
            held["client"] = OptionHistoricalDataClient(os.environ.get("ALPACA_API_KEY", ""), os.environ.get("ALPACA_SECRET_KEY", ""))
        q = held["client"].get_option_latest_quote(OptionLatestQuoteRequest(symbol_or_symbols=[sym], feed=OptionsFeed.INDICATIVE))[sym]
        return (float(q.bid_price), float(q.ask_price)) if q.ask_price else None
    except Exception:
        return None


def session_close_on(day: date, held: dict = {}):  # noqa: B006 - one calendar lookup per day per process
    """A past day's close from the exchange calendar (13:00 on half days), or None if the market was closed."""
    if day not in held:
        from ..broker import AlpacaPaperBroker

        held[day] = AlpacaPaperBroker(os.environ.get("ALPACA_API_KEY", ""), os.environ.get("ALPACA_SECRET_KEY", "")).session_close(day)
    return held[day]


def tl_live(c: Config, now: datetime, held: dict = {}) -> None:  # noqa: B006 - one quote client per process
    """One minute of the trend line strategy's live paper simulation (paperbot/tlsim.py live_step)."""
    from .. import tlsim

    close = today_close(now)
    if close is None or now > close + timedelta(minutes=2):
        return
    if "options" not in held:
        from alpaca.data.historical.option import OptionHistoricalDataClient

        held["options"] = OptionHistoricalDataClient(os.environ.get("ALPACA_API_KEY", ""), os.environ.get("ALPACA_SECRET_KEY", ""))

    def quote(sym: str):
        from alpaca.data.enums import OptionsFeed
        from alpaca.data.requests import OptionLatestQuoteRequest

        try:
            q = held["options"].get_option_latest_quote(OptionLatestQuoteRequest(symbol_or_symbols=[sym], feed=OptionsFeed.INDICATIVE))[sym]
            return (float(q.bid_price), float(q.ask_price)) if q.ask_price else None
        except Exception:
            return None

    for tf, (_, warm) in tlsim.TFS.items():  # 1-minute, 5-minute and 1-hour candles, each its own paper trades
        bars, _ = market_for(c).minutes("SPY", warm + 1)
        for said in tlsim.live_step(c.log_dir / "tlsim", tlsim.live_bars(bars, close.time(), now, tf), now, close.time(), quote,
                                    tlsim.Params(), tf):
            print(f"{now:%H:%M:%S} trend line sim {tf}: {said}", flush=True)


def alert_checks(config_path: Path, sleep=time.sleep) -> None:
    """Check the page's alerts every 15 seconds while there's trading (4:00 to 20:00 on weekdays)."""
    from ..journal import Journal
    from ..notify import Alerts, build_channel

    phone, kept = None, {}
    while True:
        try:
            c = Config.load(config_path)
            now = datetime.now(c.schedule.tz)
            store = alerting.AlertStore(c.log_dir)
            active = [a for a in store.load() if a.get("status") == "active"]
            if phone is None:
                journal = Journal(c.log_dir, lambda: datetime.now(c.schedule.tz))
                phone = Alerts(build_channel(c.alerts, c.log_dir), c.alerts, journal, lambda: datetime.now(c.schedule.tz))
            try:
                state = json.loads((c.log_dir / "scan_state.json").read_text())
            except (OSError, ValueError):
                state = {}
            # the 1-minute line keeper: trend lines kept drawn on your watchlist and held symbols, once a minute, after the
            # last minute's candle has settled (paperbot/linekeeper.py)
            minute = now.replace(second=0, microsecond=0)
            if c.scan.line_keeper and kept.get("minute") != minute and now.second >= 20 and alerting.checking_hours(now, True):
                kept["minute"] = minute
                held = [x["symbol"] for x in (state.get("holdings") or []) + (state.get("options") or []) if x.get("symbol")]
                lists = Watchlists(c.log_dir / "watchlists.json", []).by_name()
                syms = list(dict.fromkeys(s.upper() for s in held + [x for v in lists.values() for x in v]))[:8]
                mk, keeper = market_for(c), linekeeper.LineKeeper(c.log_dir)
                for sym in syms:
                    try:
                        bars = live_minutes(mk, sym, now)
                        for said in keeper.run(sym, bars, c.schedule.tz, now):
                            print(f"{now:%H:%M:%S} lines: {said}", flush=True)
                    except Exception as e:  # one symbol's candles failing doesn't stop the rest
                        print(f"line keeper {sym}: {e!r}", flush=True)
                # the 5-minute, 1-hour and 4-hour keepers, as each such regular-hours candle closes (lined up from 9:30,
                # the last one at 16:00), and once when the service starts during the session
                into = now.hour * 60 + now.minute - 570  # minutes since 9:30
                for tf in ("5m", "1h", "4h"):
                    step = linekeeper.FRAMES[tf][0]
                    slot = "close" if into >= 390 else into // step
                    if kept.get(tf) == (now.date(), slot) or now.weekday() >= 5 or not 1 <= into <= 392:
                        continue
                    kept[tf] = (now.date(), slot)
                    hk = linekeeper.LineKeeper(c.log_dir, tf)
                    for sym in syms:
                        try:
                            got, _ = mk.minutes(sym, KEEPER_SESSIONS[tf])
                            for said in hk.run(sym, resample_minutes(got, step, False), c.schedule.tz, now):
                                print(f"{now:%H:%M:%S} lines: {said}", flush=True)
                        except Exception as e:
                            print(f"line keeper {tf} {sym}: {e!r}", flush=True)
            # the trend line strategy, live on SPY's 1-minute candles: paper trades only, priced on the latest quote
            if kept.get("tl") != minute and now.second >= 8 and now.weekday() < 5 and time_of(9, 31) <= now.time() <= time_of(16, 2):
                kept["tl"] = minute
                try:
                    tl_live(c, now)
                except Exception as e:
                    print(f"trend line sim: {e!r}", flush=True)
            # the position guard: your positions (from the scanner) against the lines on their symbols, around the clock
            if (state.get("holdings") or state.get("options")) and alerting.checking_hours(now, True):
                m, lines_store = market_for(c), Drawings(c.log_dir / "drawings.json")

                def candles(sym: str):
                    return live_minutes(m, sym, now)

                from ..coach import note_for

                for e in Guard(c.log_dir).run(state, candles, lines_store.get, c.schedule.tz, now,
                                              lambda title, msg, pri: phone.send(title, msg, pri), today_close(now),
                                              lambda sym, label: note_for(c.log_dir, sym, label, now)):
                    print(f"{now:%H:%M:%S} guard: {e['text']}", flush=True)
            elif state.get("updated") and not (state.get("holdings") or state.get("options")):
                # the scanner read your account and you hold nothing: the guard's last positions are history now
                if Guard(c.log_dir).clear(now):
                    print(f"{now:%H:%M:%S} guard: no positions held; cleared the last ones", flush=True)
            if active and alerting.checking_hours(now, any(a.get("session") == "24h" for a in active)):
                lists = Watchlists(c.log_dir / "watchlists.json", []).by_name()
                lines = Drawings(c.log_dir / "drawings.json")
                for e in alerting.evaluate(store, market_for(c), lists, now, lambda title, msg: phone.send(title, msg, "high"),
                                           lines.find):
                    print(f"{now:%H:%M:%S} alert: {e['message']}", flush=True)
        except Exception as e:  # nothing here may stop the page
            print(f"alert check failed: {e!r}", flush=True)
        sleep(15)


def ai_checks(config_path: Path, sleep=time.sleep) -> None:
    """An AI's read on each symbol you hold, every few minutes of regular hours and soon after the guard flags
    something (paperbot/coach.py): Groq's free tier by default, or Claude. Its own thread: a read takes seconds, and the
    guard's 15-second checks don't wait."""
    from ..coach import PROVIDER_LABELS, ClaudeReader, CoachError, OpenAIReader, context
    from ..config import load_dotenv
    from ..guard import regular_now
    from ..journal import Journal
    from ..llm import OPENAI_COMPATIBLE
    from ..notify import Alerts, build_channel

    phone, clients = None, {}
    while True:
        try:
            c = Config.load(config_path)
            sc, tz = c.scan, c.schedule.tz
            coach = Coach(c.log_dir)
            now = datetime.now(tz)
            guard = Guard(c.log_dir).load()
            held = [p for p in guard.get("positions") or [] if not p.get("error") and p.get("verdict")]
            if not sc.ai_monitor or not held or not regular_now(now, today_close(now)):
                sleep(15)
                continue
            provider = sc.ai_monitor_provider
            label = PROVIDER_LABELS.get(provider, provider)
            env_name = "ANTHROPIC_API_KEY" if provider == "anthropic" else OPENAI_COMPATIBLE[provider].key_env
            load_dotenv(Path(config_path).parent / ".env")  # a key added since start-up counts at once
            key = _env_value(Path(config_path).parent / ".env", env_name)
            if key and key != os.environ.get(env_name):  # and so does a replaced one (keys expire)
                os.environ[env_name] = key
                clients.pop(provider, None)
                coach.status(None)
            if not os.environ.get(env_name):
                coach.status(f"Add your {label} API key to .env ({env_name}=...) to turn on the AI's read.")
                sleep(30)
                continue
            if coach.waiting(now):  # after an error (no credit, a bad key, rate limits), not every 15 seconds
                sleep(15)
                continue
            if provider == "anthropic":
                models = [sc.ai_monitor_model]
                model = sc.ai_monitor_model
            else:  # a free tier: the first model with allowance left today
                models = list(dict.fromkeys([sc.ai_monitor_model, *sc.ai_monitor_fallback_models]))
                model = coach.usable(models, now, sc.ai_monitor_daily_tokens)
                if model is None:
                    coach.status(f"Today's free {label} allowance for the chart reads is used up ({', '.join(models)}); "
                                 "they start again tomorrow.", 1800, now)
                    sleep(15)
                    continue
            if provider not in clients:
                if provider == "anthropic":
                    import anthropic

                    clients[provider] = anthropic.Anthropic(timeout=120.0, max_retries=2)
                else:
                    import openai

                    clients[provider] = openai.OpenAI(base_url=OPENAI_COMPATIBLE[provider].base_url,
                                                      api_key=os.environ[env_name], timeout=120.0, max_retries=1)
            reader = (ClaudeReader(clients[provider], model, sc.ai_monitor_effort) if provider == "anthropic"
                      else OpenAIReader(clients[provider], provider, model, sc.ai_monitor_effort))
            if phone is None:
                journal = Journal(c.log_dir, lambda: datetime.now(tz))
                phone = Alerts(build_channel(c.alerts, c.log_dir), c.alerts, journal, lambda: datetime.now(tz))
            try:
                state = json.loads((c.log_dir / "scan_state.json").read_text()).get("symbols") or {}
            except (OSError, ValueError):
                state = {}
            try:
                charts = json.loads((c.log_dir / "scan_chart_1m.json").read_text()).get("symbols") or {}
            except (OSError, ValueError):
                charts = {}
            for sym in dict.fromkeys(p["symbol"] for p in held):
                why = coach.due(sym, now, sc.ai_monitor_minutes, guard.get("events") or [])
                if not why:
                    continue
                mine = [p for p in held if p["symbol"] == sym]
                mk = market_for(c)
                bars = live_minutes(mk, sym, now)
                bars = [b for b in bars if b.t + timedelta(minutes=1, seconds=20) <= now]  # settled candles only
                if len(bars) < 30:
                    continue
                half_hour = now.timestamp() - 1800
                events = [e for e in guard.get("events") or [] if e.get("symbol") == sym and e.get("kind") != "hold"
                          and e["t"] >= half_hour]
                alerts = [e for e in _journal_today(c.log_dir, now) if e.get("event") == "alert" and sym in str(e.get("title"))
                          and datetime.fromisoformat(e["ts"]).timestamp() >= half_hour
                          and not str(e.get("title", "")).startswith(("HOLD", *PROVIDER_LABELS.values()))]
                text, allowed, span = context(sym, mine, bars, state.get(sym), charts.get(sym),
                                              Drawings(c.log_dir / "drawings.json").get(sym), events, alerts, now,
                                              today_close(now), tz)
                try:
                    read = coach.run(sym, mine, text, allowed, span, reader, now, why,
                                     lambda title, msg, pri: phone.send(title, msg, pri))
                    print(f"{now:%H:%M:%S} {label} {model}: {sym} ({why}): " + "; ".join(
                        f"{p['position']} {p['lean']}" for p in read["positions"]) +
                        f" ({sum(read['usage'].values())} tokens, ${read['usd']:.3f})", flush=True)
                except CoachError as e:
                    if e.spent:  # that model's free day is over: the next one takes the next pass
                        coach.mark_spent(e.spent, now)
                    else:
                        coach.status(str(e), e.wait, now)
                    print(f"{now:%H:%M:%S} {label} {model}: {sym}: {e}", flush=True)
                    break
        except Exception as e:  # nothing here may stop the page
            print(f"AI read failed: {e!r}", flush=True)
        sleep(15)


def psychology_checks(config_path: Path, sleep=time.sleep) -> None:
    """The Market psychology read at its times each day (config psychology.at); a time missed while the computer
    slept is made up when it wakes."""
    from zoneinfo import ZoneInfo

    while True:
        try:
            c = Config.load(config_path)
            pc = c.psychology
            store = psychology.Store(c.log_dir)
            now = datetime.now(timezone.utc)
            if (pc.enabled and not psychology.running() and not psychology.failed_recently(store, now)
                    and psychology.due(now, store.latest(), pc.at, ZoneInfo(pc.timezone))):
                psychology.start(c, Path(config_path).parent, store)
        except Exception as e:  # nothing here may stop the page
            print(f"market psychology check failed: {e!r}", flush=True)
        sleep(60)


def desk_checks(config_path: Path, sleep=time.sleep) -> None:
    """The AI desk's background watch (paperbot/desk_watch.py): every few minutes of regular hours, and soon after the
    guard fires EXIT or Against you, each position against the bigger charts and the plans you took; phone alerts only
    on a change. Its own thread: the guard and the AI read don't wait for it."""
    from .. import desk_watch as dw
    from ..agents.ask import make_ask
    from ..agents.watch_graph import ai_check
    from ..journal import Journal
    from ..notify import Alerts, build_channel

    phone, done, events_seen = None, None, set()
    while True:
        try:
            c = Config.load(config_path)
            now = datetime.now(c.schedule.tz)
            w = dw.Watch(c.log_dir)
            positions, events = dw.fresh_positions(c.log_dir, now)
            urgent = [e for e in events if e.get("kind") in dw.EVENT_KINDS and now.timestamp() - e.get("t", 0) <= 300
                      and f"{e.get('kind')}|{e.get('t')}|{e.get('symbol')}" not in events_seen]
            due = dw.slot(now) != done or urgent
            if w.settings()["enabled"] and positions and dw.regular_session(now) and due:
                done = dw.slot(now)
                events_seen |= {f"{e.get('kind')}|{e.get('t')}|{e.get('symbol')}" for e in urgent}
                if phone is None:
                    journal = Journal(c.log_dir, lambda: datetime.now(c.schedule.tz))
                    phone = Alerts(build_channel(c.alerts, c.log_dir), c.alerts, journal, lambda: datetime.now(c.schedule.tz))
                lines = Drawings(c.log_dir / "drawings.json")
                sent = w.step(market_for(c), positions, events, now, c.scan, lines.get,
                              lambda title, msg, pri: phone.send(title, msg, pri),
                              ai_check(make_ask(c, Path(config_path).parent)))
                for row in sent:
                    print(f"{now:%H:%M:%S} desk watch: {row['title']}: {row['text']}", flush=True)
        except Exception as e:  # nothing here may stop the page
            print(f"desk watch failed: {e!r}", flush=True)
        sleep(20)


def audit_checks(config_path: Path, sleep=time.sleep) -> None:
    """The AI signal check in the background (paperbot/ai_audit.py): every EVERY_MINUTES of regular hours, the new labels
    on the switched-on symbols (and the ones you hold) and intervals. Its own thread: nothing else waits for it."""
    from .. import ai_audit as aa
    from .. import desk as desk_mod

    done = None
    while True:
        try:
            c = Config.load(config_path)
            now = datetime.now(c.schedule.tz)
            a = aa.Audit(c.log_dir)
            st = a.settings()
            slot = (now.date(), (now.hour * 60 + now.minute) // aa.EVERY_MINUTES)
            if st["enabled"] and aa.regular(now) and slot != done and not aa.STATE.get("running"):
                done = slot
                held = [p["symbol"] for p in desk_mod.positions(c.log_dir)]
                symbols = list(dict.fromkeys([*st["symbols"], *held]))[:6]
                lines = Drawings(c.log_dir / "drawings.json")
                got = aa.run_symbols(market_for(c), c.scan, c.schedule.tz, c.log_dir, aa.make_ask(Path(config_path).parent),
                                     symbols, st["tfs"], now, lines.get)
                if got and got.get("checked"):
                    print(f"{now:%H:%M:%S} AI signal check: {got['checked']} labels checked ({', '.join(symbols)})", flush=True)
        except Exception as e:  # nothing here may stop the page
            print(f"AI signal check failed: {e!r}", flush=True)
        sleep(30)


def _env_value(path: Path, name: str) -> str:
    """One value from .env as it is now ("" if it isn't there)."""
    try:
        for line in Path(path).read_text().splitlines():
            k, _, v = line.strip().partition("=")
            if k.strip() == name:
                return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _journal_today(folder: Path, now: datetime) -> list[dict]:
    """Today's journal lines (logs/YYYY-MM-DD.jsonl), the last 2,000."""
    try:
        lines = (Path(folder) / f"{now.date().isoformat()}.jsonl").read_text().splitlines()[-2000:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def serve(config_path: Path, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    import uvicorn

    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("the web page only listens on this computer (127.0.0.1)")
    app = create_app(config_path)
    threading.Thread(target=morning_reports, args=(Path(config_path).resolve(),), daemon=True).start()
    threading.Thread(target=alert_checks, args=(Path(config_path).resolve(),), daemon=True).start()
    threading.Thread(target=ai_checks, args=(Path(config_path).resolve(),), daemon=True).start()
    threading.Thread(target=psychology_checks, args=(Path(config_path).resolve(),), daemon=True).start()
    threading.Thread(target=desk_checks, args=(Path(config_path).resolve(),), daemon=True).start()
    threading.Thread(target=audit_checks, args=(Path(config_path).resolve(),), daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    print(f"paperbot web: {url}  (this computer only; Ctrl-C to stop)", flush=True)
    if open_browser:
        import webbrowser

        threading.Timer(1.0, webbrowser.open, [url]).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")

