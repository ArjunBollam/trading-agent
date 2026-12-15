# 8. History

Everything in order, with why. Dates are when the change landed (ET unless noted). `CHANGELOG.md` has the long form of
the early work; `git log` has every commit message.

## Before the first commit (CHANGELOG.md)

- **2026-10-25** First version: the Alpaca paper options agent on LangGraph, "the AI proposes, code decides"; the
  `llm.provider` setting (Anthropic, xAI, Groq). Research rounds 1 and 2 (`docs/RESEARCH.md`, 140 sources): performance
  report, stale-quote refusal, losing-streak breaker, news sanitizing, intraday features, setup alerts, breakeven stop,
  scalp profile, FOMC/CPI/jobs blackouts, earnings blocks, delta/OI/decay limits, runaway protection, check-config,
  simulate-exits, preflight, eval-prompts, replay.
- **2026-10-26** Strategy profiles (default, scalp, aggressive). Robinhood chart signals (`paperbot scan`, read-only MCP).
- **2026-10-27** Option positions in the scan and a SPY-only live scan; chart, candlestick (thinkorswim's full list) and
  Fibonacci patterns; a live symbol list changeable while running; 10-second live checks; the web page; the bigger
  picture (context.py) and "forming" warnings for tops and bottoms; pre-market and after-hours scanning.
- **2026-10-28** VWAP bounces/rejections need a real touch (0.1 ATR, not 0.15%), after NVDA candles 24-26¢ short were
  called rejections.

## Commits

| Date | Commit | What and why |
|---|---|---|
| 10-27 | `43d778c` | First commit: the paper-trading bot, the read-only Robinhood scanner, the web dashboard |
| 10-27 | `04bc24d` | Web: one request per refresh, charts load lazily, content-hashed static files (an open page gets new code) |
| 10-27 | `cacce70` | Web: renew the token after a server restart instead of failing changes with "wrong token" |
| 10-27 | `7c375af` | Scanner runs 4:00-20:00 (pre/regular/post) and scans each session's last candle (15:55 was never scanned) |
| 10-28 | `950fc5a` | VWAP touch in ATRs; an extreme-RSI override (held back counter-signals) |
| 10-28 | `c18c7ec` | Removed the extreme-RSI override (signals against an open position reach the phone again); the VWAP touch rule stays |
| 11-16 | `fb426d5` | Order flow from the trade tape; AI model fallbacks; glossary tooltips (explain.py); launchd services |
| 11-16 | `f72b964`, `da052e2` | README screenshots and showcase header |
| 11-16 | `09b165d` | Dashboard: delta and CVD panel under each chart |
| 11-16 | `0fa38b3` | Every chart signal checked against order flow (agrees / disagrees / mixed); CVD trend in the bigger picture |
| 11-17 | `3ce80b9` | `orderflow.check_mode: filter`: a signal or live cross order flow disagrees with becomes log only |
| 11-24 | `596ea34` | QQE Long / QQE Short labels (TradingView defaults), display only |
| 11-25 | `f70b7da` | A 1m / 5m switch for every dashboard chart |
| 11-25 | `455763e` | S/R breaks, squeeze, smart money overlays; the signal audit and Audit tab; the morning report; catch-up after sleep; labels only claim levels their candle reached (after a "VWAP rejection" on a candle that never reached VWAP) |
| 11-25 | `7d2d46c` | README screenshots refreshed |
| 11-27 | `02d8bfd` | **Charts tab** (TradingView-style), **Alerts tab**, trend lines with break/retest, risk helper, positions on the chart, **position guard**, VWAP coil signal. 478 tests |
| 11-27 | `70951bf` | **1-minute line keeper**: auto falling/rising 1m lines through the day, saved as `auto1m-` drawings. 486 tests |
| 11-27 | `3471eee` | **AI read on held positions** (coach.py, Groq free tier), every point checked against the data |
| 11-28 | `b9cb2d3` | **Candle pattern labels** on the Charts tab (scanner rules, chart's own closed candles), memoized. 507 tests |
| 11-28 | `89368b9` | Label cleanup after "With you" appeared 3× on one candle: one label per candle and side ("×3", "+2"), "1m" tag, guard labels only on ≤ 15m charts; toolbar **Candle patterns** switch; "Alert all lines" removed; Hammer + Hanging man on one candle fixed (13 times in 6 days); guard "Not checked" instead of an empty error; AI watch prices keep only what the price is. 510 tests |
| 11-28 | `974f574` | README: three Charts tab screenshots (no holdings or P&L in them: the repo is public) |
| 11-28 | `1ecd877` | Guard, line keeper, AI read, 24h chart and alerts judge the whole market's candles by day (Robinhood's only overnight): SPY 13:53 Nov 27 closed 727.92 on Robinhood, 728.18 on the tape. 513 tests |
| 11-28 | `cf406d0` | The newest 16 minutes come from Robinhood's live candles, not IEX (Robinhood within 1¢ of the tape on 79% of SPY minutes vs 33% for IEX; IEX nearly empty before/after hours). 514 tests |
| 11-28 | `1bad785` | **Trend line sim**: the reel's strategy, 40-day backtest with real 0DTE prices, video-style replay page, live paper simulation. 535 tests |
| 11-28 | `dc38073` | This knowledge base (`docs/kb/`) and `CLAUDE.md` |
| 11-28 | `b669811` | Trend line sim strategies **C** (the Charts tab's break and retest on line keeper lines, guard exit) and **Tori Trades** (the same on Auto trend lines), after the owner asked how the sim compares with the Charts tab. C −$618, Tori Trades −$959 over 40 days. 547 tests |
| 11-29 | `1f1d1c1` | Charts tab: dragging back no longer snaps to the newest candles (an indicator pane's reset pulled the chart back); **1h and 4h line keepers**. Trend line sim: keeps your zoom while playing; **1m / 5m / 1h candle switch** with warm-up days and option candles of the same size (5m: C +$662, Tori Trades +$979). 553 tests |
| 11-29 | `ff700f7` | Trend line sim **Manual mode**: you place calls and puts (with optional stop and target) while the candles play and the lines draw themselves; priced on the real option (`/api/tlsim/price`); 4h candles in the sim. 555 tests |
| 11-29 | `ed1666a` | Sim fixes after the owner's testing: a chosen day shows and plays **only its own candles** from 9:30 (warm-up days hidden, used for lines/Stochastic); your manual trades from the first candle (no 9:45 limit, no "play on to its first candle" block); zoom kept when stepping back with Follow off; keys work after typing a stop; settings remembered on reload |
| 11-30 | `1d47587` | AI read: Groq's strict-schema rejection (answer missing `patterns`/`watch`) no longer stops the read; the turned-down answer is used and checked, else one non-strict retry. 557 tests |
| 11-30 | `3529bec` | Line keeper: a broken 1m line goes 30 minutes after its break (broken pre-market lines stayed until 6 h after their last point and cluttered the open; the owner read them as old). 1h/4h unchanged. 558 tests |
| 11-30 | (next) | Charts tab: lines straight on every session. Past the newest candle a minute chart now runs one interval a candle (the 50-candle average had counted last night's gap: on a Regular-hours 1m chart at 10:18 the keeper's lines bent up or down ~20× too fast, the owner's screenshot); lines on another session's clock break over nights instead of joining steeply or running flat; solid unless they break |
| 11-30 | (next) | Line keeper on 1m, **5m (new)**, 1h and 4h: 5m/1h/4h on regular-hours candles with candle clocks (`rth:5`, `rth:60`, `rth:240`: one step a candle), so solid and straight on the Regular hours chart (0 px bends checked on every interval); each interval's keeper lines (and their Break/Retest marks) show on that interval only. The old extended-hours 1h/4h lines broke into dashed pieces nightly on the owner's Regular hours 1h/4h charts and piled onto each other's charts. 560 tests |
| 11-30 | (next) | Charts tab, live: zoomed in on the newest candles, the chart now moves on with each new candle (they used to land past the right edge); the RSI pane and price chart stay in step (scrolling the RSI pane right after a reload was dropped); indicators refresh with every reload (they were frozen at page load) |
| 12-01 | (next) | Trend line sim, Manual: stepping back before your trade's exit reopens it (panel, Close and chart agree); Close said "No open trade" at 12:45 on Nov 27 after the half-day close-out had closed the put at 12:50. Buy is refused before a later trade of yours. Tested in the browser on 1m, 5m and 1h: stop, close-out, Close, step back, replay, reload |
| 12-03 | (next) | Line keeper: a broken line says so, ", broke HH:MM" in its name and `broke` on the drawing; drawn solid to the break candle, faded and dashed after it. The owner's 1m up line from 08:37 (wick lows 08:37 and 09:17, broke 09:23 pre-market) cut through the Regular hours candles looking unbroken. Break times checked against the chart's candles (4 of 4 5m lines, to the pixel). 561 tests |
| 12-04 | (next) | Audit: the Charts tab's candle-pattern labels are now checked live too (source `cdl`, 1m and 5m, Audit tab row "Candle patterns"); `claims.py` gained textbook checks for the 23 kinds it lacked (on/in neck, thrusting, tri-stars, gapping plays, mat hold, breakaway, ladder bottom...). A one-off check of 7,321 labels, every watchlist symbol, every chart from 1m to 1D, found 2 wrong: Deliberation on the SPY (2022-03-21) and SOXL (2024-05-22) daily charts, where one close fell. Fixed: it needs three rising closes. The owner's SPY 1m Shooting stars (11:12, 11:29, 11:39) check out. 573 tests |
| 12-05 | (next) | Claude skills: 10 of the 11 skills from Jakeschincariol/day-trader-skill (commit 3d0f4ef, MIT) installed in `.claude/skills/` (scanner, news, entry, exit, timemachine, risk, budget, alerts, analyst, pelosi). Left out `trader-broker`, the one that places orders; each SKILL.md got an "In this project (paperbot)" note saying never to place an order. Reviewed first: GET requests to Yahoo, SEC, stooq, Nasdaq Trader and House/Senate disclosure sites only, nothing uploaded, files only under `trader/` (now in `.gitignore`). Its 315 tests pass on Python 3.7 and 3.13; `entry.py check SPY` ran live. They are Claude helpers for stocks, separate from paperbot's code `trader/config.json` (not in git): $5,000 budget with paperbot's limits, $25 max loss a trade (0.5%), $100 a day (2%), 6 entries a day, entries 9:45-15:30 ET, flat by 15:55 ET, options off, `sec_user_agent` empty for the owner to fill. Tested: 4 SPY shares with a $2.50 stop pass; 11 shares ($27.50) and 9:40 entries are blocked. Caveat: trader-risk counts an option's risk per share, not per contract (x100), so `allow_options` stays false |
| 12-06 | (next) | **Day trader tab** (new page, `#daytrader`): the ten day-trader-skill tools with every command (24) and every option (259) as form fields, read from the scripts themselves (`daytrader_schema.py`), so none is missed. Run, Stop, repeat every N min with a notification when an alert rings or an entry triggers, live output, the same command for a terminal, Your limits (`trader/config.json`), recent runs, the `trader/` files. Safe by construction: only the scripts' own options, paths inside `trader/`, no shell, no API keys passed, trader-broker refused; no order buttons. Tested in the browser: all 24 commands on live data, Stop, repeat, the alert notification, saving limits. 593 tests |
| 12-06 | (next) | Day trader tab **guide**: a 20-step tour that pops up when the tab opens (switch: "Show the guide when this page opens", on by default, per browser; **Guide** button any time). It walks one trade (limits, scan, news, entry/buying, exit plan/selling, odds, size, risk, buy on Robinhood, alerts to sell) and each part of the page, highlighting it. Says plainly: paper only, long side only, no tool promises profit. Checked in the browser: all 20 steps on screen at 1024×768 and 1600×1000, the switch on/off, keys, Esc. Also fixed: the skill list floated over Your limits on windows under 1500 px |
| 12-06 | (next) | **Market psychology tab** (new page, `#psychology`, `psychology.py`): what traders online say, read at 08:00 and 20:00 Central and on Read now. StockTwits, Cboe put/call, Yahoo and Benzinga headlines work; Reddit is read with API keys (the owner's app creation was refused, "Max clients have been reached", so it waits for Reddit's approval); Facebook groups and pages can't be read automatically (no API; logged-in reading breaks Facebook's terms), so a paste box takes copied text. Code counts every line (bullish/bearish words, calls/puts, tickers); Claude writes the summary, checked (quotes word for word, known sources, no made-up percentages). First live read: sources fine, summary failed for lack of Anthropic API credit. 611 tests |
| 12-08 | (next) | Charts: **each interval has its own lines** (yours too, horizontal ones included: a 1m line no longer shows on 5m and the other way round), and the **line keeper starts fresh every day**: old keeper lines go on its first pass of the day; 1m and 5m draw only from candles since the 9:30 ET open (nothing pre-market); 1h and 4h redraw from history at 9:31. The **Auto trend lines** overlay on 1m-5m charts likewise uses only the last day's candles from 9:30 (`chartdata.lines_on`). Asked at 09:09 ET to clear a cluttered pre-market SPY 1m chart before the open; all keeper lines were cleared by hand (backups in `logs/`). 614 tests |
| 12-08 | (next) | Fix: after the open no 1m line came. Cutting the candles before 9:30 meant the 9:31 low couldn't be a swing point (it needs 3 candles on its left) and 14 candles were needed for any line. Now the earlier candles are context and only the line's points must be from 9:30 (keeper and Auto trend lines). At 09:39 SPY had one swing low (9:31) and had climbed without a pullback, so no line was possible yet. 615 tests |
| 12-08 | (next) | Charts tab: **Options volume and big trades** switch (Overlays). A pane of call and put contracts per candle, and labels for option sweeps of $250K+ (the 30 biggest a day) on the candle each began in, from Alpaca's option candles and trades; read in the background, finished days saved in `logs/optionflow/`. The owner's TrendSpider NVDA $145 call sweep shows on the 09:47 candle with TrendSpider's numbers (4,272 contracts, $328,944). Tested in the browser (switch on/off, saved setting, hover, pane). 624 tests |
| 12-08 | (next) | **Insider sells tab** (new page, `#insiders`, `insiders.py`): company insiders' sales and purchases from every SEC Form 4 filed that day (EDGAR full-text search, then each filing's XML), the last 10 weekdays. Sales, buys and sells vs buys totals count only lines whose price is within that day's candle (1% either way); the rest are listed apart. Largest sales and buys, by company sold vs bought. Read in the background, again every 10 minutes until EDGAR closes for the day, saved in `logs/insiders/`. Checked against the owner's CatalystPit post: its five sales match to the share. Tested in the browser (Dec 7 and 8 read live: 580 and 598 filings, none failed). 637 tests |
| 12-10 | (next) | Charts tab: **1m ⇄ 5m arrows** on every chart (`‹ 1m` / `5m ›`, right edge, half-way down; `.ct-flip`). One click flips that chart between 1-minute and 5-minute candles; the button of the interval showing is highlighted; the dropdown still has every interval. Asked for so the owner doesn't pick from the dropdown each time. Tested in the browser (1m → 5m → 1m, highlight, no console errors). 638 tests |
| 12-10 | (next) | Fix: **overnight candles on the Extended 4:00-20:00 chart.** Since Monday 2026-12-07 Alpaca's SIP returns the overnight market's candles too (20:00-4:00, about 260 a night), and `Market.minutes` passed them on: Extended charts got 20:00 and 00:00 candles (the owner's SPY 4h chart showed "Dec 7" twice, and an 18:46 after-hours high and a 20:00 low became swing points), and 24-hour charts had Robinhood's overnight candles twice. `Market.minutes` now keeps 4:00-20:00. Found while answering why the 4h chart had no line from the last 2-3 days (none qualified: the newest swing points weren't confirmed yet, or every line through them was closed through or broken). 639 tests |
| 12-10 | (next) | Charts: the arrows step through **1m, 5m and 4h** (`‹ 1m 5m 4h ›`; `CT_FLIP`, `ctFlipStep`): `›` longer, `‹` shorter, or click one; the interval showing is highlighted and a dead-end arrow greyed out. 639 tests |
| 12-10 | (next) | Market psychology: **Muse's emailed digest** (`musemail.py`). Reddit won't give paperbot API keys, but Muse (Meta's agent) can read Reddit and X; the owner set it to email a digest (`source | time | text | link`, then a Muse summary) at 7:45 AM/PM Central. Each read takes the newest one from the mailbox in `.env`, read-only; posts count under their subreddit (via Muse) or "More Reddit and X (via Muse)"; Muse's summary is its own panel, never counted. The hand-off: a Claude scheduled task with the Gmail connector saves the digest at 7:55 AM/PM Central (`python -m paperbot.musemail save`); IMAP with an app password is the unused alternative. 646 tests |

- **2026-12-13** AI desk tab: a new, separate tab (the owner asked that Charts, Dashboard and Report stay
  untouched). Timeframe alignment by code (`htf.py`: 1W/1D/4h/1h, plus 15m/5m for day trades) and a LangGraph trade-plan
  graph (`agents/`) where code lists candidate plans, the AI picks one, code checks it and loops back, and the card waits
  for Took it / Pass (`interrupt`). Modes: 0DTE day trade, swing up to 1 week. From Claude's and Muse's research on
  existing LangGraph trading projects. 34 new tests (680).

- **2026-12-13** AI desk background watch and backtest fixes: a thread (`desk_checks`) checks your
  positions against the bigger charts every 5 minutes of regular hours and after guard EXIT / Against you, follows the
  plans you took, pushes "AI desk" alerts only on changes, and asks the AI (LangGraph `watch_graph`, checked by code) at
  most 15 times a day. Plan rules from the 20-session backtest: stop 0.5 ATR+, reward:risk 1.5-6, day limits 20 min+, a
  code gate against plans every bigger chart opposes. 692 tests.

- **2026-12-13** Old data shown as now: the guard clears its positions when nothing is held; the Charts
  card marks an old snapshot and expired options, dates old AI reads; `/api/coach` sends only held symbols and no
  expired hold-off; one AI answer per position (an Nov 30 AVGO read with two leans popped up on every poll). 695 tests.

- **2026-12-14** AI desk charts: a score strip and a candle chart in every timeframe card (EMAs, the
  structure fact's four swing points, levels by ID, drawn lines, price now, your plan's entry/stop/target), from the
  same closed candles as the facts (`htf.chart_series`, `desk.build(charts=True)`, `/api/desk?charts=1`). Found while
  checking the background watch for the owner: it runs and caught the taken plan's stop (1m close 711.32 at 09:50,
  said at 09:55), but ntfy.sh refused every phone alert from 09:46 (429, its daily limit), as on 12-10 and 12-11.

- **2026-12-14** Phone alerts moved from ntfy.sh to Telegram (`alerts.provider: telegram` in config.yaml,
  config.aggressive.yaml, config.scalp.yaml; the owner's bot token and chat ID in `.env`), because ntfy.sh's free tier
  refused everything past ~250 a day. `TelegramChannel.send` now waits out a short 429 (up to 5 s, twice) and cuts
  messages at 4,096 characters. Phone commands come from the Telegram chat too. Test alert and the bot's start alert
  delivered 18:42 ET.

- **2026-12-14** AI desk **Live charts**: the Charts tab itself in a frame at the top of the AI desk
  (`/desk-charts`, `DESK_EMBED`), with its own saved layout, following the desk's symbol and showing the plan's
  entry/stop/target (and, if on, the desk's levels). No Charts tab file changed. desk.js's start line moved to the end
  of the file (a `const` defined below it had stopped the tab from loading for a few minutes while it was built).

- **2026-12-14** Break and retest marks: line keeper lines are tracked only from when they can exist (second swing
  point + 3 confirming candles, `trendlines.known_from`) and from the side their direction says price was on. Found
  while reviewing the owner's trades: hindsight marks on 1m candles for 5m/1h keeper lines (SPY 11:18/11:19,
  13:42/13:43, 09:50), which the Charts tab hid but the AI read, line alerts and the Trend line sim's live view used;
  the 5m line's real 13:05 break now shows on 1m too. 701 tests.

- **2026-12-14** AI desk **AI signal check** (`ai_audit.py`): every Charts tab label and the keeper's
  trend lines on 1m-1D checked by a free AI (Gemini if keyed, Groq qwen/gpt-oss-20b); the AI writes the tests a label
  needs and code works them out; a second look at failures; background every 5 min and Check now. `qqe.qqe_lines`
  (QQE's numbers, signals unchanged). Also an explainer page on breaker blocks (artifact) for the owner. 709 tests.
- **2026-12-14** AI signal check: Gemini 3.8 Flash first now that the owner added GEMINI_API_KEY (gemini-2.5-flash was
  retired, 404); a retired model moves on to the next.
- **2026-12-14** AI signal check order, at the owner's request: OpenAI (ChatGPT, OPENAI_API_KEY, paid per token)
  first, then Groq, then Gemini last, each until used up (429/daily), retired (404) or its key refused. 710 tests.
- **2026-12-14** OpenAI key added: models gpt-5.4-mini, gpt-4.1-mini (gpt-5-mini isn't offered); the account has no API
  credit, so OpenAI is passed over with "no API credit left" (`agents/ask._openai`, also for the AI desk) and Groq answers. 711 tests.

- **2026-12-15** Lower-wick scalp (`wicksim.py`, the owner's idea) written and tested second by second on 60
  days of real SPY and 0DTE option trades: it loses; see 06. Places no orders. Asked alongside: trading options through
  Robinhood's MCP (possible from the owner's agent account; the project rule and `READ_ONLY_TOOLS` still forbid it).

## Questions answered along the way (no code change)

- 2026-11-30, data only: at the owner's request, SPY's 13 hand-placed lines from Nov 19-27 (ids `ac6c86ad`, `night-up`,
  `night-high`, `hour-down`, `nov19-high`, `today-1m-down`, `today-5m-down`, `lvl-727.80`, `lvl-729.27`, `lvl-720.40`,
  `lvl-718.43`, `scalp-1m-down`, `today-low`) were deleted through `/api/drawings` (they cluttered the 1h/4h charts as
  dashed pieces). Alerts keep their own copy of a line (`alerts.drawn_line` falls back to it), so the 21 SPY alerts set
  on them (18 active, 3 paused) would have kept firing about lines no longer on the chart: deleted too, at the owner's
  request (`/api/alerts/{id}` action delete). 6 other alerts remain.

- Do 5-minute auto trend lines exist? Since 2026-11-30, yes (`auto5m-`, regular hours). Before that only 1-minute ones
  (and from 11-29 1h/4h) were kept automatically.
- Why did the dashboard's candle-pattern signals "disappear"? The dashboard shows today only; on a weekend it's empty.
- GEX / options terms (gamma exposure, call/put walls, gamma flip, max pain, debit/credit spreads, iron condor) were
  explained for a Reddit post; a GEX page was proposed (Alpaca has gamma and open interest for SPY/QQQ, not SPXW;
  Schwab's API via thinkorswim would give SPX and real quotes) but not built.
- Was TrendSpider's "$328,000 of NVDA $145 calls expiring Friday at 9:47" true (12-08)? Yes, checked on Alpaca's option
  trades (`OptionHistoricalDataClient.get_option_trades`, NVDA261211C00145000): 09:47:41.920-.962 ET, 4,272 contracts
  at $0.77 = $328,944, 46 prints on 16 exchanges in the same millisecond (a sweep); NVDA 130.85, so +10.8% to the
  strike. Not knowable from the tape: one trader or several, buyer or seller, opening or closing (tomorrow's open
  interest tells), hedge or bet. Flow services find these by scanning the public options tape (OPRA) for big premium,
  same-millisecond multi-exchange sweeps, trades at the ask, size over open interest, short-dated out of the money.
- Is the 1m line keeper working (12-10, "no solid 1m lines today" at 17:08)? Yes: it drew about 60 SPY 1m lines from 9:56 on and redrew them as price moved, but a 1m line is taken off 30 minutes after a candle closes through it (`BROKEN_FOR`), so only the last half hour's (after-hours) lines were left, bunched past 16:00 on the Regular hours chart. The dashed "3 touches" lines are the Auto trend lines overlay.
