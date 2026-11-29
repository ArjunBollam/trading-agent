# 4. The web dashboard (`paperbot web`)

Starlette app in `paperbot/web/server.py`, served by launchd `com.paperbot.web` at http://127.0.0.1:8765/. Static files
in `paperbot/web/static/`: `index.html` (every tab's markup), `app.js` (shared helpers and most tabs), `charts.js`
(Charts and Alerts tabs), `tlsim.js` (Trend line sim), `app.css`. The chart library is TradingView Lightweight Charts
4.1.3 from unpkg.com, loaded on demand (`loadChartLibrary()` in `app.js`).

## Principles

- It reads what the other processes write (`logs/scan_state.json`, the journal, kill-switch files) and changes things
  only through the same files and commands the CLI uses, so the page, the CLI and an AI tool see one state.
- It never talks to Robinhood itself except by running the read-only `paperbot scan`, and by borrowing the scanner's
  sign-in read-only for candles (never signs in or renews it).
- **Local only**: listens on 127.0.0.1, rejects other `Host` headers (DNS rebinding), and every POST needs the token
  printed into the page at start (`window.PAPERBOT_TOKEN`, sent as `X-Paperbot-Token`). After a server restart the page
  fetches the new one from `/api/token` and retries once (`api()` in `app.js`).
- Static files are versioned by a content hash (`?v=` in `index.html`'s `{{V}}`) and cached a year, so an open page picks
  up new code on reload and old copies are never served. A code change to `server.py` needs a service restart; a change
  to static files only needs a page reload.
- Polling: the Dashboard tab polls `/api/dashboard` every 5 s; other tabs poll the lighter `/api/status` every 15 s.
  Polling pauses while the browser tab is hidden.

## Tabs (nav order) and what they use

| Tab | Script | Data | What it shows |
|---|---|---|---|
| Dashboard | app.js | `/api/dashboard`, `/api/chart` | Each live symbol's 5m (or 1m, switch) candles with signal labels, levels (VWAP, HOD/LOD, opening range, prior-day, pivots), QQE/S/R/SQZ/SMC overlays, order-flow delta/CVD panel; positions with live P&L; today's signal feed with filters; add/remove live symbols |
| Charts | charts.js | `/api/chart-data`, `/api/drawings`, `/api/watchlists`, `/api/quotes`, `/api/guard`, `/api/coach`, `/api/studies` | TradingView-style charts, drawings, position guard, AI read; see [05-charts-tab.md](05-charts-tab.md) |
| Report | app.js | `/api/reports`, `/api/reports/{id}` | The morning report with its 4-hour chart; a dot when a new one is unread |
| Signals | app.js | `/api/signals`, `/api/dates` | Any day's signals from the journal, searchable, counts per kind |
| Audit | app.js | `/api/audit` | The signal audit by indicator: right, wrong, missed, loosely worded, second-source agreement, what came next |
| Alerts | charts.js | `/api/alerts`, `/api/alerts/{id}` | Create/pause/delete alerts; matches log; a dot on new matches |
| Trend line sim | tlsim.js | `/api/tlsim`, `/api/tlsim/day`, `/api/tlsim/live` | Backtest results and the video-style replay; see [06-trend-line-sim.md](06-trend-line-sim.md) |
| Patterns | app.js | `/api/patterns` | Every pattern by group, each set to alert / log only / off |
| Settings | app.js | `/api/settings`, `/api/config` | Every scanner setting with its description; changes go to `logs/settings.json` over config.yaml (applied by a running scan within one check); full config read-only |
| Paper bot | app.js | `/api/killswitch`, `/api/commands`, `/api/commands/{name}`, `/api/journal` | Kill switch (halt AI entries, halt all, resume), command buttons with output, the day's journal |

The top bar shows status pills: scanner state and next session, audit counts, market session, bot state.
Tab switching: `showTab(name)` in `app.js` toggles `.tab.active` and calls `loaders[name]()`; the URL hash is the tab
(`#charts`, `#tlsim`, `#chart/SPY` for one dashboard chart full page).

## API routes (`create_app()` in server.py)

| Route | Method | Purpose |
|---|---|---|
| `/` | GET | The page, with the token and asset version filled in |
| `/api/token` | GET | Current token (after a restart) |
| `/api/glossary` | GET | Every signal kind's meaning and example, for tooltips (`explain.py`) |
| `/api/overview`, `/api/status`, `/api/dashboard`, `/api/state` | GET | Scanner state, sessions, pills; the dashboard's one-request refresh |
| `/api/chart` | GET | The 1-minute candles the live scanner keeps for the dashboard's 1m charts |
| `/api/signals`, `/api/dates` | GET | A day's signals from the journal; the days that have any |
| `/api/audit` | GET | The audit's results |
| `/api/reports`, `/api/reports/{id}` | GET | Morning reports, and what price did since |
| `/api/live-symbols` | GET/POST | The live scanner's symbols |
| `/api/patterns` | GET/POST | Pattern alert / log / off states |
| `/api/settings` | GET/POST | Scanner settings overrides |
| `/api/config` | GET | The effective config (read-only) |
| `/api/killswitch` | GET/POST | HALT / HALT_ALL / resume |
| `/api/journal` | GET | The day's journal events |
| `/api/commands`, `/api/commands/{name}` | GET/POST | The Paper bot tab's commands (`COMMANDS` dict); "changes" ones ask first |
| `/api/chart-data` | POST | One Charts-tab chart (`chartdata.build`) |
| `/api/studies` | GET | The indicator catalog |
| `/api/quotes` | POST | Last price and previous close for watchlist symbols |
| `/api/drawings` | GET/POST | A symbol's drawn lines (`?symbol=`); POST replaces them, merged with the line keeper's |
| `/api/watchlists` | GET/POST | Named watchlists |
| `/api/alerts`, `/api/alerts/{id}` | GET/POST | Alerts and their matches; pause/resume/delete |
| `/api/guard` | GET | The position guard's state and recent events |
| `/api/coach` | GET | The AI read on held positions |
| `/api/tlsim` | GET | Trend line sim backtest summary (`{"ready": false}` before one is run) |
| `/api/tlsim/day?date=YYYY-MM-DD` | GET | One backtest day (404 if not run, 400 on a bad date) |
| `/api/tlsim/live` | GET | Today's live view (`?tf=`; cached 10 s; `{"closed": true}` when the market is closed) |
| `/api/tlsim/price` | GET | Manual mode: a trade's option price on a candle (`tlsim.manual_price`; today the live quote) |

## Paper bot tab commands (`COMMANDS` in server.py)

status, report, replay, check-config, profiles, preflight, simulate-exits, **tl-sim** ("Trend line backtest"), rehearse,
scan (print-only), outlook, test-alert, and the ones that change things and ask first: watch-once, cycle, flatten.

## Background threads in the web service

`morning_reports` (the 10:00 Central report), `alert_checks` (every 15 s: alerts, line keeper each minute, position
guard, Trend line sim live step each minute 9:31-16:02), `ai_checks` (the AI read). Helpers: `market_for(c)` (one cached
`Market` with Alpaca and, if `ROBINHOOD_MCP_URL` is set, Robinhood candles), `today_close(now)` (exchange calendar,
13:00 on half days, cached per day), `live_minutes(market, sym, now)` (the 1-minute candles the guard, keeper and AI
judge).
