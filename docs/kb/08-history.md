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
| 11-30 | (next) | Charts tab, live: zoomed in on the newest candles, the chart now moves on with each new candle (they used to land past the right edge); the RSI pane and price chart stay in step (scrolling the RSI pane right after a reload was dropped); indicators refresh with every reload (they were frozen at page load) |

## Questions answered along the way (no code change)

- Do 5-minute auto trend lines exist? No: only 1-minute (`auto1m-`) lines are kept automatically; a 1m line shows on 5m and
  15m charts (hidden past 15× its interval). 5-minute auto lines were discussed and deferred.
- Why did the dashboard's candle-pattern signals "disappear"? The dashboard shows today only; on a weekend it's empty.
- GEX / options terms (gamma exposure, call/put walls, gamma flip, max pain, debit/credit spreads, iron condor) were
  explained for a Reddit post; a GEX page was proposed (Alpaca has gamma and open interest for SPY/QQQ, not SPXW;
  Schwab's API via thinkorswim would give SPX and real quotes) but not built.
