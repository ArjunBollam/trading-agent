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
| Day trader | daytrader.js | `/api/daytrader*` | The ten day-trader-skill tools (`.claude/skills/`): every command (24) with every option (259) as a form field, read from the scripts themselves; Run / Stop / repeat every N min (while the page is open; a notification when an alert rings or an entry triggers); live output; the same command line to paste in a terminal; Your limits (`trader/config.json`); recent runs; the files in `trader/`. Paper only: no order buttons, trader-broker never runs |
| Market psychology | psychology.js | `/api/psychology*` | What traders online are saying, read at 08:00 and 20:00 Central (config `psychology.at`) and on **Read now**: Claude's crowd mood, summary, calls vs puts, states of mind with checked quotes, themes, the contrarian view; the crowd lean counted by code; calls/puts mentions beside Cboe's put/call ratios (5 days); each source's status and counts; most named tickers; earlier reads; a paste box for Reddit and Facebook text. Information only |
| Insider sells | insiders.js | `/api/insiders`, `/api/insiders/refresh` | Company insiders' sales and purchases from SEC Form 4s by filing day (last 10 weekdays): sales, buys and sells-vs-buys totals of price-checked lines; the largest of each (one insider at one company a row), the ones left out of the totals apart; by company, sold vs bought, searchable. See below. Information only |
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
| `/api/daytrader` | GET | Day trader: the skills with every command and option, limits, `trader/` files, runs |
| `/api/daytrader/preview`, `/api/daytrader/run` | POST | The command line for a form (or why it's refused); start it |
| `/api/daytrader/runs`, `/api/daytrader/runs/{id}?since=N`, `/api/daytrader/runs/{id}/stop` | GET/GET/POST | Runs (kept in memory until a restart), one run's output from character N, stop one |
| `/api/daytrader/file?path=trader/...`, `/api/daytrader/config` | GET, GET/POST | Read a `trader/` file; the limits (validated against the pack's example; `paper` stays true) |
| `/api/insiders?day=` | GET | Insider sells: a filing day's totals, largest sales and buys, by company, the 10 days offered with their totals; starts a read when the day is due |
| `/api/insiders/refresh` | POST | Read the day's new filings now (refused while it's being read or once it's final) |
| `/api/psychology` | GET | Market psychology: the latest read, progress, earlier reads, pastes (no text), sources, next read |
| `/api/psychology/refresh` | POST | Read every source now (refused while a read is going) |
| `/api/psychology/paste`, `/api/psychology/paste/{id}/delete` | POST | Add pasted text (`source`, `text`, up to 500,000 characters); remove one |
| `/api/tlsim/price` | GET | Manual mode: a trade's option price on a candle (`tlsim.manual_price`; today the live quote) |

## Market psychology tab (`psychology.py`)

- **What it can read, and why.** StockTwits (SPY, QQQ and trending streams, 5 pages each: ~300 messages, many with
  the author's own Bullish/Bearish tag), Cboe's daily put/call ratios, Yahoo Finance headlines (SPY, QQQ, DIA, IWM RSS;
  Yahoo's comments have no feed) and Benzinga's own news feed (in place of its Facebook page).
- **Reddit** (r/wallstreetbets, r/stocks, r/Daytrading, r/WallstreetWhales, r/investing) reads hot posts and every
  comment, "load more" included, once `REDDIT_CLIENT_ID` and `REDDIT_CLIENT_SECRET` (and optionally `REDDIT_USERNAME`)
  are in `.env`: application-only OAuth, no Reddit password; at most `reddit_max_requests` (900) calls a read, and the
  note says how many comments were left unread. Reddit blocks reading without keys (403), and on 2026-12-06 the
  owner's attempt to create an app at reddit.com/prefs/apps said "Max clients have been reached": keys now need
  Reddit's approval ("register to use the API"). Until then each subreddit shows "needs API keys".
- **Facebook** (Stock Options Traders group 1236843014530640; TrendSpider, Ash Crypto, Benzinga, Watcher Guru pages):
  no automated reading. Meta removed the Groups API in April 2024, pages need a Meta-approved business app, and
  reading through a logged-in browser breaks Facebook's terms (accounts get banned). The **paste box** takes what the
  owner copies (⌘A ⌘C on a thread or group): lines of 4+ words count, buttons/counters/repeats dropped; a paste
  counts for 36 h. Reddit threads can be pasted too. No connector in the registry reads Reddit or Facebook posts.
- **Muse's emailed digest** (since 2026-12-10, `musemail.py`, `psychology.muse_read`): Muse (Meta's personal AI agent,
  no API) reads Reddit and X for the owner and emails a digest every weekday at 7:45 AM and 7:45 PM Central, subject
  "paperbot crowd read", just before the 8:00/20:00 reads: one post a line, `source | time | text word for word | link`,
  then Muse's own summary under a "Muse summary" heading. Each read opens the mailbox in `MUSE_EMAIL` **read-only**
  (IMAP `select(readonly=True)`, `BODY.PEEK`: nothing marked read, moved or deleted) and takes the newest such email of
  the last 13 h. Lines wrapped by the mail are joined; other lines are left out and counted. Posts from a listed
  subreddit (r/wallstreetbets, "WSB", r/stocks...) count under it (state **via Muse**, so WSB still counts double);
  the rest (r/options, r/thetagang, X replies...) under **More Reddit and X (via Muse)**. Muse's summary is shown as
  its own panel and given to Claude marked second-hand; it never counts in the crowd lean. paperbot can't check the
  posts against Reddit or X, and the source notes say so. States: needs setup (no `.env` keys), no email yet, error
  (e.g. a refused sign-in: needs an app password). The owner set Muse up on 2026-12-10 (Facebook left out for now:
  Muse couldn't connect the account); addresses and the app password live only in `.env`, never in logs or the page.
- **Counting (code):** a line leans bullish if it has more bullish words than bearish ones (calls, moon, 600c, 🚀...
  against puts, crash, 590p, 🐻...); lean = (bullish − bearish) ÷ (lines that lean) × 100. StockTwits uses its authors'
  tags when 20+ are tagged. Overall crowd lean: each source with 20+ leaning lines, WSB and the FB group ×2, news left
  out. Calls/puts: mentions of "calls"/"puts"/strikes. Tickers: cashtags or a list of common tickers in capitals.
- **Claude's summary** (`psychology.model`, default claude-opus-5-5; ANTHROPIC_API_KEY) reads a sample: up to 160
  lines a source (320 for WSB and the FB group; Reddit's most upvoted comments, other text spread evenly through it),
  300 characters each. Checked before it's shown: a quote not word for word in that sample, a source it wasn't given,
  or a sentence with a percentage not in its data is dropped and counted. Told never to suggest trades. About
  9,000 tokens without pastes (~$0.10 a read on Opus), up to ~46,000 with big pastes (~$0.25).
- Reads run in their own thread (one at a time); a time missed while the Mac slept is made up when it wakes; a read
  that fails outright isn't retried for 30 min. Files: `logs/psychology/` (see 07).
- 2026-12-06: the first live read worked for StockTwits (291 messages), Cboe (5 days), Yahoo (19) and Benzinga (25),
  but the summary failed: **the Anthropic account has no API credit**. The coach uses Groq's free tier instead, but
  Groq's ~8,000 tokens a minute can't take a 9,000+ token read.

## Insider sells tab (`insiders.py`, since 2026-12-08)

Asked for after the owner saw a CatalystPit "Insider sells" post on Facebook (Dec 8: 54 sales by 25 insiders, $50.7M).
- **Data**: SEC EDGAR. EDGAR full-text search (`efts.sec.gov/LATEST/search-index?forms=4&startdt=&enddt=`, 100 hits a page)
  lists every Form 4 and 4/A filed that day, with each filing's XML; each XML is read from the EDGAR archive. At most 8
  requests a second (SEC's limit is 10), 4 at once: ~600 filings a day, ~80 seconds. The daily index
  (`daily-index/.../form.YYYYMMDD.idx`) wasn't used: it's posted days late (on Dec 8 the newest was Dec 4).
  User-Agent: `SEC_USER_AGENT` from `.env` if set (SEC asks for a name and email), else "paperbot/1.0 (personal research
  tool)", which SEC accepted. The owner's email is never sent unless they put it there.
- **What counts**: lines of the shares table (not options) with code S (sale) and P (purchase). Awards (A), option
  exercises (M/X/O), shares withheld for tax (F), gifts (G), conversions and the rest are counted apart in the notes.
  4/A amendments aren't counted (they restate earlier filings).
- **Price check**: each line's price against that day's Alpaca candle (SIP, not split-adjusted), low to high with 1%
  either way (trades outside 9:30-16:00 aren't in the candle). Totals count checked lines only; the rest are listed
  under "Not in the totals": "price outside the day's range" (usually an offering or private sale at a set price, e.g.
  JCAP's 6M shares at $18.48 when it traded $19.07-19.52 on Dec 8) or "price not checked" (no candle: OTC, funds, no
  ticker; or no price filed). Without Alpaca keys nothing is checked.
- **Rows**: one insider at one company that day (lines and filings added up; "2 filings", trade dates as a range).
  Tags: 10b5-1 plan (the form's box or the line's footnote), indirect (trust, fund, family), "+$X not counted".
  The same sale can appear on separate lines for separate trusts (ANET Dec 7: Jayshree Ullal's sales for Trust for
  Child 1 and Child 2): both are in the filing, both count.
- **Reading**: in the background when the tab asks for a day that's due; a day still taking filings is read again
  every 10 minutes while the tab is open (only new filings are fetched; a filing that fails is tried again); final once
  a read starts after 22:30 ET that day with none failed (EDGAR takes filings until 22:00 ET), then never read again.
  Saved in `logs/insiders/<day>.json`.
- **Checked against the post (Dec 8)**: SPOT Soderstrom 20,910 sh $13.5M, KR Cosset 171,924 sh $12.2M, AUGO Sousa Mauad
  127,798 sh $9.22M (2 filings, Dec 4-7), FIX Lane 5,000 sh $5.66M, WMB Pickle 29,650 sh $2.15M: all the same. The
  tab's totals are bigger (338 sales, $302M): the post covers fewer filings.

## Day trader tab (`daytrader.py`)

- The page never knows a script's options by heart: `daytrader_schema.py` loads each script in its own process, stops its
  `main()` at `parse_args` and returns the argparse commands and options (cached until the script changes).
- A run is `python -I SCRIPT COMMAND --option value -- POSITIONALS`, built only from those options: no shell, values
  can't start with `-`, file options (`--out`, `--write`, `--plan`, `--offline`...) only inside `trader/`, a bare
  environment (PATH, HOME, LANG, TMPDIR, SEC_USER_AGENT: no API keys), its own process group (Stop kills it).
  At most 6 at once; 20 min each (`entry watch` 8 h, scanner 1 h). `trader-broker` is refused even if installed.
- **Guide** (`daytrader-guide.js`): a 20-step tour that pops up each time the tab opens, while "Show the guide when
  this page opens" is ticked (top of the tab, and in every step; kept in this browser as localStorage `dt-guide`
  on/off, on until switched off). The **Guide** button opens it any time. It highlights each part and walks one
  trade: limits, scanner, news, entry (buying), exit plan (selling), time machine, budget, risk, buy on Robinhood,
  alerts to sell, then the command line, Run/Stop/Repeat, output, runs, files, research. Next/Back, arrow keys, Esc;
  it reopens the tool you had open when it closes. The limits step shows your current dollar limits.
- Exit codes are the tools' answers: 1 often means "nothing triggered / nothing rang / market closed", not an error.
- Tested 2026-12-06 in the browser: all 24 commands run on live data (analyst needs `sec_user_agent`), Stop on
  `entry watch`, repeat, the alert notification, saving limits.

## Paper bot tab commands (`COMMANDS` in server.py)

status, report, replay, check-config, profiles, preflight, simulate-exits, **tl-sim** ("Trend line backtest"), rehearse,
scan (print-only), outlook, test-alert, and the ones that change things and ask first: watch-once, cycle, flatten.

## Background threads in the web service

`morning_reports` (the 10:00 Central report), `alert_checks` (every 15 s: alerts, line keeper each minute, position
guard, Trend line sim live step each minute 9:31-16:02), `ai_checks` (the AI read). Helpers: `market_for(c)` (one cached
`Market` with Alpaca and, if `ROBINHOOD_MCP_URL` is set, Robinhood candles), `today_close(now)` (exchange calendar,
13:00 on half days, cached per day), `live_minutes(market, sym, now)` (the 1-minute candles the guard, keeper and AI
judge).
