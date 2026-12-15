# paperbot knowledge base

What this project is, how every part works and why it was built that way, from the first commit (2026-10-27) to
the latest. Written so a question about the project can be answered from here without reading the code. The code
is the final word: when a file here and the code disagree, the code is right and this file needs fixing.

Last brought up to date: 2026-12-14, after the AI signal check's provider order: OpenAI, then Groq, then Gemini (committed and pushed to main). 711 tests.

## Files

| File | What's in it |
|---|---|
| [01-system-overview.md](01-system-overview.md) | What paperbot is, the four background services, how data flows, the hard safety rules, the module map |
| [02-paper-trading-bot.md](02-paper-trading-bot.md) | The AI paper-trading agent on Alpaca: decision cycle, order funnel, risk gate, exits, kill switch, profiles, AI providers |
| [03-scanner-and-signals.md](03-scanner-and-signals.md) | The read-only Robinhood scanner: every signal, the bigger picture, order flow, live crosses, the signal audit, the morning report |
| [04-web-dashboard.md](04-web-dashboard.md) | The local web page: server, security, background threads, every API route, every tab |
| [05-charts-tab.md](05-charts-tab.md) | The Charts tab in depth: data sources, chart building, overlays, candle patterns, drawings, line keeper, position guard, AI read, label rules, front-end structure |
| [06-trend-line-sim.md](06-trend-line-sim.md) | The Trend line sim tab: the reel's strategy, the engine, the 40-day backtest and its results, the player, live paper trading |
| [07-data-files-and-config.md](07-data-files-and-config.md) | Every file under `logs/`, every config file and key block, `.env` names, launchd jobs and their logs |
| [08-history.md](08-history.md) | Every commit, in order, with what changed and why; the changes before git (CHANGELOG) |
| [09-conventions-and-decisions.md](09-conventions-and-decisions.md) | How to work on this project: accuracy rules, label rules, times, commits, privacy, Mac quirks, open caveats |

## Quick facts

- Repo: `~/trading-agent` (GitHub `ArjunBollam/trading-agent`, **public**). Branch `main`. Python 3.13 in `.venv`
  (`.venv/bin/python`). The separate `~/paperbot` folder is an older, unrelated copy: don't work there.
- Run the tests: `.venv/bin/python -m pytest -q` (no keys or network needed).
- The web page: http://127.0.0.1:8765/ (launchd job `com.paperbot.web`, log `~/Library/Logs/paperbot/web.log`).
- Restart a service after a code change: `launchctl kickstart -k gui/$(id -u)/com.paperbot.web` (or `.spy-live`,
  `.audit`, `.bot`). The page reloads changed static files on its own (content-hashed URLs).
- Times in the code and on the page are New York (ET). The owner gives times in US Central (one hour earlier).
- Nothing ever places an order on Robinhood. Robinhood access is read-only, over its MCP server. The only orders
  anywhere are Alpaca **paper** orders from the trading bot.

## Where to change what

| To change | Look in |
|---|---|
| What the AI is asked or told | `paperbot/prompt.py`, `paperbot/graph.py`, `config.yaml` `strategy:` and `llm:` |
| A risk limit or exit rule | `config.yaml` `risk:` / `exits:`, enforced in `paperbot/risk.py`, `paperbot/exits.py`, `paperbot/protect.py` |
| A scanner signal | `paperbot/patterns.py` (indicator/level signals), `paperbot/formations.py` (chart, candlestick, Fibonacci, coil) |
| A signal's tooltip text | `paperbot/explain.py` |
| How the audit checks a signal | `paperbot/claims.py`, `paperbot/signal_audit.py` |
| A Charts tab feature | `paperbot/web/static/charts.js` (page), `paperbot/chartdata.py` (server), `paperbot/charting.py`, `paperbot/studies.py` |
| Where candles come from | `paperbot/market.py` (`Market.minutes`, `around_the_clock`), `paperbot/robinhood.py` |
| Trend lines, break/retest | `paperbot/trendlines.py`; auto 1-minute lines `paperbot/linekeeper.py` |
| Position guard events | `paperbot/guard.py`; their chart labels `ctgLabels` / `ctGroupMarks` in `charts.js` |
| The AI read on positions | `paperbot/coach.py`; the card `ctgCard` / `ctgClaude*` in `charts.js` |
| The Trend line sim | `paperbot/tlsim.py`, `paperbot/web/static/tlsim.js` |
| The AI desk tab | `paperbot/htf.py` (timeframe facts), `paperbot/desk.py` (snapshot), `paperbot/desk_watch.py` (background watch), `paperbot/ai_audit.py` (AI signal check), `paperbot/agents/` (graphs), `web/static/desk.js` |
| A new web tab | `index.html` (nav button + `<section id="tab-NAME">`), a script registering `loaders.NAME`, routes in `server.py` |
| A command on the Paper bot tab | `COMMANDS` in `paperbot/web/server.py`, the command itself in `paperbot/__main__.py` |

## Keeping this up to date

When a change alters behavior, a rule, a file, a route or a default, update the matching file here in the same commit,
add a line to [08-history.md](08-history.md), and bump "Last brought up to date" above.
