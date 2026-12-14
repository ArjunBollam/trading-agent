# 1. System overview

## What paperbot is

Four things in one Python package (`paperbot/`), sharing one `config.yaml` and one `logs/` folder:

1. **An AI paper-trading bot** for short-dated options on Alpaca's paper (simulated) account. "The AI proposes, code
   decides": an LLM suggests trades as JSON; plain Python checks each one against hard risk limits, places the order and
   runs every exit. See [02-paper-trading-bot.md](02-paper-trading-bot.md).
2. **A read-only chart scanner** on the owner's real Robinhood account (positions, watchlist, SPY by default). It finds
   buy and sell signals on 5-minute candles and pushes them to the phone (ntfy), saying whether each goes with or against
   a held position. It never trades. See [03-scanner-and-signals.md](03-scanner-and-signals.md).
3. **A local web dashboard** (http://127.0.0.1:8765/) over both, plus a TradingView-style Charts tab, alerts, a
   position guard, an AI read on held positions and a trend line strategy simulator. See
   [04-web-dashboard.md](04-web-dashboard.md), [05-charts-tab.md](05-charts-tab.md), [06-trend-line-sim.md](06-trend-line-sim.md).
4. **Checkers**: a signal audit that re-derives every signal from scratch once a minute, and backtest tools
   (`simulate-exits`, `tl-sim`).

## Hard rules (never break these)

- **Nothing places an order on Robinhood.** `robinhood.py` only allows `READ_ONLY_TOOLS`: `get_accounts`,
  `get_equity_positions`, `get_equity_historicals`, `get_option_positions`, `get_option_instruments`,
  `get_equity_quotes`, `get_option_quotes`. Any other tool name is refused in code before a request is sent, and a test
  checks the list.
- **The bot only trades Alpaca paper.** The broker adapter always builds the paper client, checks its URL is
  `paper-api.alpaca.markets`, and refuses live keys (they start with `AK`). There is no live-trading code path.
- **`orders.py` is the only module that places or cancels orders.** A test fails if any other module calls
  `submit_order`, `cancel_order` or `close_all`.
- The position guard, the AI read, the line keeper, alerts and the Trend line sim are **information only**.
- Secrets live in `.env` (gitignored) and `~/.config/paperbot/robinhood-oauth.json` (mode 600). Never commit them, and
  never type keys or passwords on the owner's behalf.

## The four background services (macOS launchd)

Installed by `deploy/launchd/install.sh <profile>`; plists in `~/Library/LaunchAgents/`, logs in
`~/Library/Logs/paperbot/`. They don't always start by themselves after a reboot (see
[09-conventions-and-decisions.md](09-conventions-and-decisions.md)).

| Job | Command | What it does |
|---|---|---|
| `com.paperbot.web` | `paperbot web` | The web page and its API, plus three background threads (below). Restarts always. Log `web.log` |
| `com.paperbot.spy-live` | `caffeinate -i paperbot scan --live` | The live scanner: 5-minute signals 4:00-20:00 ET weekdays, 10-second live level crosses, phone alerts, `logs/scan_state.json`. Log `spy-live.log` |
| `com.paperbot.audit` | `paperbot audit --live` | Re-checks every signal once a minute; Audit tab; phone alert on a wrong one (10 a day at most). Log `audit.log` |
| `com.paperbot.bot` | `caffeinate -i paperbot --profile aggressive run` | The paper-trading bot (aggressive profile). Log `bot.log` |

The README also describes an optional `com.paperbot.scan` job (catch-up scans at 11:32, 13:32, 15:32, 16:07); it is
not installed on this Mac.

Threads inside the web service (`serve()` in `paperbot/web/server.py`):

| Thread | Every | Does |
|---|---|---|
| `morning_reports` | 30 s | Makes the day's morning report at 10:00 America/Chicago (until 15:00 Chicago if the page was off) |
| `alert_checks` | 15 s | Page alerts (4:00-20:00 weekdays, overnight for 24h alerts); once a minute the 1-minute line keeper; the position guard every pass while positions are held (Sun 20:00-Fri 20:00); once a minute 9:31-16:02 the Trend line sim's live paper step |
| `ai_checks` | 15 s | The AI read on held positions (`coach.py`): a read per held symbol every 10 min of regular hours, within 90 s after a guard event |
| `desk_checks` | 20 s | The AI desk's background watch (`desk_watch.py`): every 5 min of regular hours and after a guard EXIT / Against you, your positions against the 1W/1D/4h/1h charts and the plans you took; phone alerts only on changes; an AI check (checked by code) at most 15 a day |

## How data flows

```
Robinhood (MCP, read-only) ──► scanner (spy-live) ──► logs/scan_state.json, logs/<date>.jsonl, phone (ntfy)
        │  sign-in borrowed read-only                         │
        ▼                                                      ▼
   live 1-min candles (newest 16 min),                  web page (Dashboard, Signals, positions for the guard)
   24-hour-market candles overnight ──┐
                                      ▼
Alpaca market data ─────────────► market.py ──► Charts tab, alerts, position guard, line keeper, AI read, Trend line sim
  (SIP whole market, 16 min late;
   IEX one exchange, live)
Alpaca paper trading ◄──────────── trading bot (orders.py only) ◄── AI (Groq by default) via llm.py
```

Candle source rule (since 2026-11-28, `paperbot/market.py`): minute candles are the whole market's (Alpaca SIP) up to 16
minutes ago; the newest 16 minutes are Robinhood's live candles (IEX only as a fallback); overnight (20:00-4:00) is
Robinhood's 24-hour market. Details in [05-charts-tab.md](05-charts-tab.md) ("Where candles come from").

## Module map (`paperbot/`)

Trading bot:
- `runner.py` the long-running process: watcher every `watch_interval_seconds`, a decision cycle every `decision_interval_minutes`.
- `graph.py` one decision cycle as a LangGraph state graph. `prompt.py` what the AI is told and the JSON schema.
- `research.py` market snapshot and the AI's read-only tools. `features.py` intraday features computed by code.
- `orders.py` the order funnel (only place orders happen). `risk.py` kill switch and the risk gate. `exits.py` code exit
  rules. `protect.py` loss limit, stale orders, code exits, broker stops. `watcher.py` the fast loop (no LLM).
- `broker.py` broker interface and the Alpaca paper adapter (also historical option bars, calendar).
- `llm.py` AI providers behind one interface, with fallbacks. `performance.py` round trips and stats.
- `journal.py` the append-only JSONL log. `notify.py` phone alerts and phone commands. `heartbeat.py` dead man's switch.
- `preflight.py`, `audit.py` (check-config), `evaluate.py` (eval-prompts), `simulate.py` (simulate-exits), `replay.py`.
- `app.py` wires the pieces; `config.py` loads and validates config; `models.py` shared data types.

Scanner and signals:
- `scanner.py` `paperbot scan`. `robinhood.py` read-only Robinhood over MCP. `livelist.py` the live symbol list.
- `patterns.py` indicator and level signals. `formations.py` chart, candlestick, Fibonacci and coil patterns (also
  `candles_by_bar` for the Charts tab). `context.py` the bigger picture. `orderflow.py` the trade tape.
- `qqe.py`, `overlays.py` (S/R breaks, squeeze), `smc.py` (smart money), `drawn.py` (their JSON for the charts).
- `optionflow.py`: options volume per candle and big option sweeps for the Charts tab (Alpaca option candles and trades).
- `explain.py` tooltip text. `claims.py` + `signal_audit.py` the audit. `outlook.py` the morning report.
- `overrides.py` settings changed at runtime (`logs/settings.json`).

Web and charts:
- `web/server.py` the API, the page, background threads. `web/static/` `index.html`, `app.js` (all tabs except Charts,
  Alerts and Trend line sim), `charts.js` (Charts + Alerts), `tlsim.js` (Trend line sim), `daytrader.js` (Day trader), `daytrader-guide.js` (its guide), `psychology.js` (Market psychology), `insiders.js` (Insider sells), `app.css`.
- `market.py` candles from Alpaca and Robinhood, cached. `chartdata.py` one chart's JSON. `charting.py` intervals and
  chart types. `studies.py` 41 indicators. `formula.py` formula charts.
- `trendlines.py` drawn lines, auto lines, break/retest tracking, the market clock. `linekeeper.py` auto 1-minute lines.
- `guard.py` the position guard. `coach.py` the AI read. `alerts.py` page alerts. `watchlists.py`.
- `htf.py` timeframe facts, levels, verdicts and "against your trade" for the AI desk tab; `desk.py` its snapshot,
  positions and logs; `desk_watch.py` its background watch; `agents/` its LangGraph graphs (`plan_graph.py` trade plan,
  `watch_graph.py` position check), runner and AI call (`ask.py`).
- `tlsim.py` the trend line strategy simulator.
- `daytrader.py` the Day trader tab's backend: runs the day-trader-skill scripts in `.claude/skills/`. `daytrader_schema.py`
  reads a script's commands and options (run in its own process).
- `insiders.py` the Insider sells tab: SEC Form 4 sales and purchases by filing day, prices checked against Alpaca's daily candles.
- `psychology.py` the Market psychology tab: reads StockTwits, Cboe put/call, Yahoo and Benzinga headlines, Reddit
  (with API keys), Muse's emailed digest (`musemail.py`) and pasted text twice a day, counts them, and has Claude
  summarise the crowd.

Tests: `tests/` (695 tests) use a fake broker, scripted AI replies and recorded candles; no network.
