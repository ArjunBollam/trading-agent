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
| AI desk | desk.js | `/api/desk`, `/api/desk/positions`, `/api/desk/plan`, `/api/desk/runs`, `/api/desk/decide` | Since 2026-12-13, a separate tab (the owner: keep Charts, Dashboard and Report as they are). Whether the 1W/1D/4h/1h charts are with or against an up (call) or down (put) trade, by code from closed candles; the levels; your positions against them; an AI trade plan from a LangGraph graph whose every answer code checks. 0DTE day trade or swing (up to 1 week) mode. See below. Information only |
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
| `/api/desk?symbol=&mode=day\|swing&charts=1` | GET | AI desk: the snapshot (each timeframe's facts, levels, verdict; alignment for up and down), symbols (positions + watchlists + SPY/QQQ), modes, this session's plan runs. With `charts=1` (the tab asks for it) also each timeframe's chart data (`snapshot.charts`). Cached 20 s, apart for with/without charts |
| `/api/desk/positions?mode=` | GET | Each position the guard sees (logs/guard.json), with the alignment for its direction |
| `/api/desk/plan` | POST | Start a plan run (`symbol`, `mode`, `direction` up/down/either) on a fresh snapshot; returns its id |
| `/api/desk/runs`, `/api/desk/decide` | GET, POST | Runs in memory (until a restart) and the last 20 answers; answer a waiting card (`id`, `choice` took/pass) |
| `/desk-charts` | GET | The Charts tab as it is, for the AI desk's Live charts frame: index.html with `DESK_EMBED` run first (own saved layout, no second desktop notification, only the Charts tab shown). No Charts file changes |
| `/api/desk/audit?symbol=`, `/api/desk/audit/run` | GET/POST, POST | The AI signal check: switches (`enabled`, `symbols`, `tfs`), today's use and limits, the run going, today's results; start a check of one symbol now (`symbol`, `tfs`; 409 while one is going) |
| `/api/desk/watch` | GET, POST | The background watch: switches (`enabled`, `ai`), each position's last status, its alerts, the plans you took |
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
  then Muse's own summary under a "Muse summary" heading. **How it reaches paperbot (the owner's choice):** a Claude
  scheduled task with the **Gmail connector** (signed in on Google's own page; no password in `.env`) finds the newest
  digest at 7:55 AM/PM Central and saves it with `python -m paperbot.musemail save --at <Date header> --file <body>` to
  `logs/psychology/muse-digest.json` (`musemail.save`/`saved`; `python -m paperbot.musemail check` says what it
  holds). Each read takes it if its email is from the last 13 h. (Also built, unused: paperbot reading the mailbox
  itself over IMAP, **read-only**, with `MUSE_EMAIL` and an app password `MUSE_EMAIL_APP_PASSWORD` in `.env`; the
  owner found app passwords too fiddly. When both exist the newer email wins.) Lines wrapped by the mail are joined; other lines are left out and counted. Posts from a listed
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

## AI desk tab (`desk.py`, `htf.py`, `agents/`, since 2026-12-13)

A tab of its own, at the owner's request: "make all the changes ... completely in a new tab", so the Charts, Dashboard
and Report tabs they rely on stay exactly as they were. It reads the same candles, lines and positions and changes none
of them (the only edits to shared files are added routes in server.py, a nav button, section and script tag in
index.html, and CSS rules scoped to `#tab-desk`). Plan behind it: research by Claude and Muse (2026-12-13), both finding
no public project that does this; both recommend code computes and decides, the AI only picks among code's options.

**Modes** (`htf.MODES`): **0DTE day trade**: trade charts 15m and 5m, bigger charts checked 1W, 1D, 4h, 1h; time limits in
minutes (20-390, ending by 16:00 ET; 5-390 until the 12-13 backtest, where 5-minute plans closed on noise). **Swing (up to 1 week)**: trade charts 1D and 4h, checked 1W and 1h; time limits
1-5 trading days.

**Timeframe facts** (`htf.read_frame`, code only, closed candles only: `htf.closed`; a 4h candle closes at 13:30 or
16:00, a day at 16:00, a week at Friday 16:00). 1h/4h from 40 sessions of 1-minute candles resampled from 9:30 (as the
keeper and Charts do), 5m/15m from 5 sessions, 1D from Alpaca daily (2 years), 1W from those days (Monday-Friday,
stamped with the first day). Each fact has an ID (`4h.F1`) and a lean: structure from the last two swing highs and lows
(3 candles each side: higher highs and higher lows = up), close vs the 50 EMA, the 20 EMA's slope over 3 candles (flat
under 0.05 ATR), smart-money swing bias (`smc.py`, with its latest BOS/CHoCH), premium/discount zone, the latest QQE
signal within 20 candles, RSI 14 (over 70 / under 30 lean), a candle pattern on the last closed candle (not disabled or
log-only ones). **Verdict**: structure counts 2; 50 EMA, 20 EMA slope, smart money, QQE 1 each; +3 or more bullish, -3 or
less bearish, else mixed. **Levels** with IDs: the two nearest unbroken swing highs above and lows below (`4h-SH1`),
20/50 EMAs, the last closed day's and week's high/low/close (`1D-PDH`, `1W-PWL`...), for day trades the session's VWAP,
high and low of day (`5m-VWAP`, `5m-HOD`), and unbroken lines from logs/drawings.json drawn on 5m/1h/4h (`4h-LN1`).

**Against your trade** (`htf.against`): for each bigger chart, a conflict when its verdict is the other way (major when
its structure is), or when its swing point, prior high/low or line (not closes or EMAs: `WALLS`) is in the way within
**one 1-hour ATR** (day) or **half a daily ATR** (swing) (`desk.NEAR_DAY/NEAR_SWING`). Why not each timeframe's own ATR:
the first version flagged a weekly low 6 points away for a 0DTE put (half a 24-point weekly ATR), so both directions
read "Against" on 12-13. Status: against (any major), caution, clear. Plus the nearest level ahead on any chart.

**Trade plan graph** (`agents/plan_graph.py`, LangGraph, `agents/runner.py` runs it in a thread):
planner (AI) -> verify (code) -> back to planner with the failed checks (3 answers at most) -> finish -> decide
(`interrupt()`: waits for Took it / Pass; on resume the node starts over, re-reads the price and marks the answer stale
past 0.3% or expired past the card's 3 min (day) / 30 min (swing)). **Code builds the candidates** (`candidates()`): entry
now, on a close through the nearest level ahead or a hold of the nearest behind (within 1 trade-chart ATR); the two
nearest stops at least 0.5 ATR away (0.25 until 12-13); the two nearest targets with reward:risk 1.5 to 6 that can be reached in the
mode's longest time limit; up to 5 per direction (U1.., D1..), with the bigger-timeframe levels in the way. The AI only
picks a candidate (or no trade), a time limit and fact IDs for and against; it writes no prose, so the card shows only
the code's prices and text (convention: never show an AI's wording about price moves). **Checks** (`check()`): IDs
exist; price order; entry distance; stop distance; reward:risk; the time limit is long enough (`needs()`: about
(distance / (2 x ATR))^2 trade-chart candles, as price travels about ATR x sqrt(candles)); at least two support facts,
all leaning the plan's way; every major conflict and every bigger-timeframe level in the way listed as against.
No candidates: "no trade" without asking the AI. Why candidates: on 12-13 the free model, asked to assemble entry, stop
and target itself, put them the wrong way round and invented IDs (code caught each); picking a candidate passed first
time. The AI: the AI read's provider and models (config `scan.ai_monitor_*`, Groq gpt-oss-20b by default,
`agents/ask.py`), its own prompt and schema; a per-minute rate limit is waited out once. A plan prompt is ~3,500 tokens.
Every run and answer: `logs/desk/runs.jsonl`, `decisions.jsonl` (the start of a track record). Threads are in memory
(`InMemorySaver`): a waiting card doesn't survive a restart.

**Rules changed after the 12-13 backtest** (20 SPY sessions, Nov 13-Dec 11, no look-ahead; report in the owner's
`~/paperbot/reports/`): stops 0.5 ATR at least, reward:risk 6 at most (`MAX_RR`: higher only came from noise-close stops,
both such AI picks were stopped), day time limits 20 minutes at least, and a code **gate** (`plan_graph.gate`): no
candidates in a direction every chart of `GATE` (day 1h/4h/1D, swing 1D/1W) points against (the AI had picked calls
against the bigger charts 4 times in 14 plans when only asked to prefer agreement).

**60-session backtest after the fixes** (Sep 18-Dec 11, SPY 759.7 -> 707.3; report in `~/paperbot/reports/`): code's
candidates break even before option costs (day +0.02R, swing +0.04R per plan, medians negative). The alignment check
**does not predict** results: per moment, day calls marked clear averaged -0.18R vs -0.00R against; puts -0.04R vs
+0.07R (the 20-session hint the other way came from 18 "clear" moments in one downtrend). The tab says so under the
alignment panel; treat the status as context. AI picks on the same 16 moments after the fixes: 6 wins of 10, -0.07R
average (no reward:risk over 6, no 5-minute limits). **Structure-only test** (12-13, same 60 sessions, gate off, also
held to the close / 5 days; report "AI desk structure-only test"): six definitions of "against" (any/2-of-3/all-3
charts' structure, verdicts only, and the reverse "with"); the structure-only ones point the right way for calls
(-0.03 to -0.08R, -0.15R held to the close) but t under 1.3, so not trusted; calls *with* the bigger charts' structure
did worst (-0.36R, t -2.9: the Sept-Oct tops before the slide). No rule changed; next would be ~250 sessions on
SPY/QQQ/NVDA testing only the structure-only rule, decided in advance.

**Charts** (since 2026-12-14; the owner: "I need something more visual like charts for the research, not just these
empty tables and boxes"). A **score strip** (SVG) puts every timeframe's score on one -6..+6 scale (structure 2 + four 1s)
with dashed lines at the +/-3 verdict gates; * marks the trade charts. Each timeframe card has a **candle chart**
(lightweight-charts, 230 px) drawn only from what the code judged (`htf.chart_series`, `desk.build(charts=True)`):
the same closed candles (1W 104, 1D 250, 4h 120, 1h 160, 15m 130, 5m 160; first view 70-120), the 20 EMA (amber) and
50 EMA (blue) from the same series as the facts, the **four swing points the structure fact compares** (older "H"/"L",
newer "HH"/"LH"/"EH" and "HL"/"LL"/"EL", green when bullish, red when bearish; one mark a candle, a candle that is both
says both), the timeframe's flat levels as dashed lines titled by ID (swing highs/prior highs red, lows green, closes
grey; EMAs, VWAP and lines aren't flat so aren't drawn as levels), unbroken drawn lines along their real path (purple,
dotted, `desk._line_paths`, same IDs as `_lines`), the price now (white), and on the trade charts the plan: the one you
took today (thick: entry blue, stop red, target green; after it ends it stays, titled "(ended)", "stop (hit)",
"target (reached)"), else the latest AI plan card. Hover shows the candle's ET time and OHLC and, on a marked candle,
the swing price and time. The mouse wheel scrolls the page (drag to pan, drag the axis to zoom); each chart keeps your
zoom across the minute refresh while symbol and mode stay the same. Test `test_each_chart_marks_the_swing_points_its_
structure_fact_names`. Checked 12-14 on live SPY: every mark matched its fact in both modes.

**Live charts** (since 2026-12-14 evening; the owner: integrate everything the Charts tab has into the AI desk "so the
charts will actually help me while the background watch runs ... as the price keeps updating", without touching the
Charts tab). The top of the left column is the **Charts tab itself in a frame** (`/desk-charts`, `desk.js` `deskLive*`),
beside the plan card and the background watch: every interval and chart type, indicators, candle-pattern and other
signals, lines and drawing, positions and the guard's marks, replay, watchlist and symbol lookup, refreshing as on the
Charts tab. Why a frame: charts.js keeps one global state (`CT`) bound to `#tab-charts`'s elements, so a second copy
can't run in one page, and copying 2,450 lines would drift. `server.py DESK_EMBED`, run before the page's scripts in the
frame only: the Charts layout and the watchlist switch are stored as `desk-ct-state-v1` / `desk-ct-watch-hidden`, so
changes there leave the Charts tab's saved layout alone (checked: `ct-state-v1` unchanged); `Notification` is a stub
(the main page already notifies; the guard-event notification has no tag and would come twice); the top bar and the
report banner are hidden and the hash stays `#charts`. Lines drawn in the frame are the same `/api/drawings` lines as on
the Charts tab (one set of lines). The frame is **unloaded while another tab is open** (a MutationObserver on
`#tab-desk`'s class), so it and the Charts tab never both refresh every few seconds. Switches (kept in localStorage):
**Follow this tab's symbol** (on: the selected chart switches when you pick a symbol above and when the frame loads, not
in between, so a symbol typed in the chart stays), **Plan lines** (on: on charts of this symbol, the plan you took today
or else the AI card's, as on the timeframe charts, `deskPlanLines`), **AI desk levels** (off: this tab's levels by ID;
30-odd lines crowd the price scale). Lines are added again when a chart makes a new series (another chart type) and
when the plan or levels change (`DESK_LIVE.keys`, a WeakMap by series). desk.js reads the frame's `CT` through the
frame's own `eval("CT")` (a top-level const isn't on `window`). Hide/Show and the dragged height are kept. Test
`test_the_live_charts_frame_is_the_charts_tab_with_its_own_layout`.

**AI signal check** (`ai_audit.py`, thread `audit_checks` in server.py, since 2026-12-14; the owner: "audit check each
signal in charts tab by making live call to any AI ... free ... including the trend line drawing for all 1m, 5m, 1h,
4h, 1 day candles"). Under Live charts. **What**: every label the Charts tab draws on closed candles, rebuilt with
`chartdata.build` (regular hours; candle patterns, QQE, S/R breaks, smart-money BOS/CHoCH, line break/retest stages)
plus the line keeper's trend lines themselves (through their two swing points, the nearest close between them, the
candle that first broke them), on 1m, 5m, 1h, 4h, 1D, for the last 1/1/3/10/30 sessions (`LOOKBACK`). **Evidence**: each
label's claim, its candles (o h l c v and body, upper/lower wick, range) and numbers code works out (level, the line's
price on a candle, smoothed RSI and QQE line via `qqe.qqe_lines`, the S/R volume oscillator). Earlier days' 1m/5m
candles carry their date (two sessions load, so "15:42" was ambiguous). **How**: the AI writes the comparisons the
label's definition needs as tests (`a_t a op k x b_t b`, or a number); **code works every test out**, so the verdict is
code's arithmetic: valid (all hold), invalid, unsure (the AI says the numbers can't decide), "AI misread" (a test names
a number not in the evidence, or a verdict with no tests), "no answer" (asked again once in the same run). Failed
labels get a **second look** (`REVIEW`): code shows the AI each failing test with its numbers and it keeps or fixes
it; the row notes the change. When the AI's own verdict and its tests disagree the row says so ("AI contradicted
itself" filter). Why tests: on 12-14 gpt-oss-20b answered "733.00 >= 749.60" and "701.80 > 702.06". **AI**, in the owner's order (12-14 evening): **OpenAI first** (`OPENAI_API_KEY`, added 12-14; gpt-5.4-mini then gpt-4.1-mini, both on the account's model
list; `OPENAI_MODEL` overrides; the account had no API credit on 12-14 (429 `credit_balance_exhausted`, now reported as
"no API credit left" and passed over, shown on the tab as "Passed over on the last answer"); billed per token on the owner's OpenAI
account, a ChatGPT subscription doesn't cover the API), **then Groq** (qwen/qwen3.8-27b, openai/gpt-oss-20b), **then
Gemini last** (gemini-3.8-flash, then gemini-flash-latest; `GEMINI_MODEL` overrides; gemini-2.5-flash is retired, 404).
Each moves on to the next when it is used up, busy (429), retired (404) or refuses its key; a provider without its
key is skipped; other errors (network, a bad answer) are reported. On 12-14 Gemini 3.8 Flash wrote complete,
right-way-round tests for all 12 sample labels where Qwen reversed some; the owner still put it last. 12 labels an
answer, 20 s apart; at most 60 answers and 200,000 tokens a day (`DAILY_CALLS`, `DAILY_TOKENS`), which also bounds the
OpenAI bill; each label once a day (`use.seen`). **When**: every 5 minutes 9:31-16:05
on the switched-on symbols (default SPY) and the ones you hold, bigger intervals first, newest first; **Check now** for
the tab's symbol. Files: `logs/desk/ai_audit.json` (switches, today's use), `logs/desk/ai_audit/<day>.jsonl` (results).
**First run (12-14 evening, SPY 1D/4h/1h/5m, 52 labels, ~28K tokens)**: it found real wording faults (1D Nov 5 "Bearish
marubozu ... no wicks" with 0.50/0.29 wicks; 1h Dec 11 10:30 "Bullish belt hold ... opened at its low" 0.07 above the
low), and about half its "invalid" were its own wrong-direction tests, which the second look mostly fixes. Treat it as a
noisy second opinion beside the Audit tab's code check, not a verdict. Groq's free daily allowance for these models ran
out the same evening (the paper bot shares them).

**Background watch** (`desk_watch.py`, thread `desk_checks` in server.py, since 2026-12-13; the owner: "make it run in
the background"). Runs whether or not the tab is open, regular hours only, on the guard's positions (logs/guard.json)
while the guard has updated in the last 10 minutes (`GUARD_FRESH`; Friday's expired SPY call stayed in guard.json over
the weekend). Every 5 minutes, and at once after a guard EXIT or Against you: each position against the bigger charts
(day mode for calls and puts, swing for shares; `mode_for`), code only. Phone alerts ("AI desk: SYMBOL", through the
same channel as the guard) **only on a change**: the first check of a position, its status changing (high priority when
it turns against), a new major conflict. **Plans you took** (Took it saves the card to `logs/desk/plans.json`) are
followed on settled 1-minute closes since then: stop closed through (high), target reached, time limit over, each once.
**AI check** (`agents/watch_graph.py`, LangGraph ask -> verify -> one retry): on a guard EXIT / Against you or a turn to
against; the AI picks intact / at risk / broken and cites code's fact IDs; code checks it (broken needs the plan's stop
closed through or a major conflict; intact needs the stop holding and two facts leaning the position's way); the alert
is the verdict and the cited facts' text (110 characters each, `short`). At most once per position per 10 minutes and 15
a day (`AI_COOLDOWN`, `AI_DAILY`), so the AI read keeps its free allowance. Switches on the tab (`/api/desk/watch`).
**What it did on 12-14 (the first real day), checked against its logs:** it ran every 5 minutes and alerted on the 705 puts;
each time the owner added contracts (1x, 4x, 5x, 6x, 7x) the key (`position` text, with the count) was new, so it sent
"Watching..." again: 5 alerts for one position. The plan taken at 09:46 (put, stop 711.25) had a 1-minute close of
711.32 at 09:50; the watch said so at 09:55 (plans are followed only on its 5-minute pass). **Neither reached the
phone: ntfy.sh answered 429 Too Many Requests from 09:46 ET.** ntfy.sh's free tier allows about 250 messages a day
per address: the scanner had sent ~200 by the open (from 04:00, mostly "BUY/SELL against the bigger picture"), and on
12-10 (668 refused) and 12-11 (372 refused) the same happened. Every refusal is in the day's journal as
`alert_failed`. The owner chose Telegram, which has no daily cap (switched 12-14 evening, see 07). Not changed yet: following taken plans every minute; one key a contract, not a count.
Verified 12-13 on real SPY data with a pretend call and EXIT: "against" (1D structure down, the Dec 11 high 3.32 above),
AI check "at risk" citing four code facts, accepted first time.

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
guard, Trend line sim live step each minute 9:31-16:02), `ai_checks` (the AI read), `desk_checks` (the AI desk's background watch). Helpers: `market_for(c)` (one cached
`Market` with Alpaca and, if `ROBINHOOD_MCP_URL` is set, Robinhood candles), `today_close(now)` (exchange calendar,
13:00 on half days, cached per day), `live_minutes(market, sym, now)` (the 1-minute candles the guard, keeper and AI
judge).
