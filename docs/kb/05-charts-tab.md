# 5. The Charts tab

A TradingView-style charting workspace on market data that is only ever read, never traded. Page: `paperbot/web/static/charts.js`
(also the Alerts tab). Server: `chartdata.py` builds one chart; `market.py` fetches candles; `charting.py` intervals and
chart types; `studies.py` indicators; `formula.py` formula charts; `trendlines.py` drawings; `linekeeper.py`,
`guard.py`, `coach.py` run in the web service's background threads.

## Where candles come from (`market.py`)

Alpaca's free plan delays the whole market's tape (SIP) by 15 minutes; IEX (one exchange, ~3% of volume) is live.
Robinhood's candles are live and close to the tape. The rule, applied everywhere (charts, alerts, guard, line keeper,
AI read, Trend line sim live):

| Candles | Source |
|---|---|
| Older than 16 minutes (`SIP_DELAY`), 4:00-20:00 weekdays | Alpaca SIP (whole market). Finished days are cached for good |
| The newest 16 minutes | Robinhood's live 1-minute candles (refreshed every `LIVE_SECONDS` = 10 s); IEX only when Robinhood isn't connected, fails, or its newest candle is > 5 min old (`Market._live_minutes`). `Market.live_feed(sym)` says which |
| Overnight 20:00-4:00 (24-hour session) | Robinhood's 24-hour market (`Market.night`), Sun 20:00-Fri 20:00 |

`around_the_clock(market, sym, sessions, minutes, now)` merges them: whole-market candles 4:00-20:00 (today all daytime
candles are the whole market's/live feed's; on an earlier day Robinhood's fill in after the whole market's last candle,
e.g. after 17:00 on a half day; a holiday keeps Robinhood's). `server.live_minutes()` is what the guard, keeper and AI
judge. Why: on Nov 27 Robinhood's daytime closes matched the tape within 1¢ on 79% of SPY minutes (98% NVDA), IEX's on
33% (60%), and IEX had 10 of 552 extended-hours minutes. SPY 13:53 on Nov 27 closed 727.92 on Robinhood vs 728.18 on
the tape, which once made a guard label untrue (fixed 2026-11-28).

The chart's footer says the source ("Alpaca 1-minute candles (whole market, newest minutes live from Robinhood)") and
from when the live feed's candles start; their volume is drawn fainter (it's that feed's share only).
Second, tick and range charts and the footprint are built from IEX trades (live), so their volume is IEX's share.

## What a chart can be (`chartdata.build`, `/api/chart-data`)

- **Intervals**: 1s-30s, minutes, hours, D/W/M, ticks (10T/100T/1000T), ranges (R0.25...), custom (7m, 90s, 250T).
  Intraday candles line up from each session's open (4:00, 9:30 regular-only, midnight for 24h).
- **Sessions** (`session`): `rth` 9:30-16:00, `ext` 4:00-20:00 (default), `24h` around the clock.
- **Types**: candles, hollow, bars, line, area, baseline, volume candles, Heikin Ashi, Renko, line break, Kagi, point &
  figure (box sizes default to ATR(14)). Renko/line break/Kagi/P&F have no time axis (`NO_TIME`).
- **Indicators**: 41 TradingView built-ins with the same defaults (`studies.py`), up to 50; an indicator can take another
  indicator's line as its source; oscillators get their own panes.
- **History**: up to 60 sessions of minute candles, 20 years daily. **Formula charts** (`SPY/QQQ`, `(AAPL+MSFT)/2`).
  **Bar replay**: each step is rebuilt as of that moment (`until`), nothing later is used. CSV export.
- **Layouts**: 1, 2, 3, 4, 6, 8, 9, 12 or 16 charts, each its own symbol/interval/type/indicators. **Watchlists** (any
  number, `logs/watchlists.json`); "Scan these" makes a list the scanner's live symbols.
- Reload: each chart reloads every 5 s with 1-2 charts on screen, 10 s up to 6, 20 s beyond, 60 s for daily (`ctTick`,
  checked every 2.5 s, only while the tab is visible). A reload keeps your zoom and (`ctKeptView`) either the newest
  candle where it was, if it was on screen, so the chart moves on with each new candle as TradingView does, or, scrolled
  back, the same candles (matched by time, so More history doesn't move them). The price chart leads and pushes its
  range to the panes; a pane leads only within 1 s of your own wheel/drag/touch on it (`v.paneInput`), never because
  its data reloaded. Each reload rebinds the indicator series to that load's values (by study id and output key).
  History: 2026-11-29 a pane's reset dragged the price chart back to the newest candles (then fixed with a 1.5 s
  `holdSync`); 2026-11-30 the owner, zoomed in live, couldn't keep the newest candles on screen: reloads restored the
  same candle positions so new candles landed past the right edge, holdSync dropped scrolling on the RSI pane after
  each reload (the two out of step), and the indicators were never refreshed after the chart was built (the RSI
  stopped at the minute the page was opened).

## Overlays (the "Overlays ▾" menu, per chart; `p.ov` flags)

| Flag | What | Default |
|---|---|---|
| `qqe`, `sr`, `sqz`, `smc` | QQE, S/R breaks, squeeze, smart money (from regular-hours candles on minute charts ≤ 30m, so they match the dashboard) | off |
| `candles` | Candle pattern labels (below) | **on**; also the toolbar **Candle patterns** switch for all charts |
| `profile`, `vpvr`, `tpo`, `footprint` | Session volume profile, visible-range profile, TPO (regular hours, POC, value area, IB, single prints), volume footprint | off |
| `auto` | Auto trend lines: through 3+ swing highs/lows (3 candles each side) no wick goes past, within 0.15 ATR, labelled with touches | off |
| `stages` | Break and retest marks on drawn lines | on |
| `positions` | Robinhood positions: average-cost line (shares) or strike line (options) with P&L. Guard labels don't depend on it | on |

### Candle patterns on the chart (since 2026-11-28)

`chartdata.candle_marks` → `formations.candles_by_bar`: for each **closed** candle of the chart's own interval, the
scanner's candlestick group (`formations._candlesticks`) on the last 30 candles up to it, minus disabled and log-only kinds
(doji, spinning top...) and swing signals (fractals, ZigZag). Only closed candles (`closed_count`); none on Heikin
Ashi (a note says why) or no-time charts. A memo keeps each chart's answers (24 charts), recomputing only the newest 60
candles, so the 5 s reload stays ~10 ms. On the page (`ctCandleLabels`): one label per candle and side ("Bullish
engulfing +1"), bullish under, bearish over; "compact" labels become a small triangle where there's no room
(`ChartLabels.draw` in app.js); hover lists every pattern with its meaning.

## Drawings and trend lines (`trendlines.py`, `/api/drawings`, `logs/drawings.json`)

- Tools: trend line (2 clicks, extends right), horizontal line, horizontal ray; magnet snaps to O/H/L/C; select, drag,
  recolor, delete (Delete key). Kept per symbol: `{id, kind: trend|hline|hray, t1, p1, t2, p2, clock: ext|rth|24h,
  extend, name, color, tf}`.
- A line moves at a steady rate per hour of **trading** (`market_clock`: nights, weekends and NYSE holidays skipped), so
  it's straight and at the same price on every interval of its session; 24h-session lines run through the night.
- On a chart of another session (a 24h keeper line on a Regular-hours chart, say) a line is drawn **solid and straight**
  as long as both clocks agree; where they don't (a night the chart leaves out, or the night an extended line doesn't
  count on a 24h chart) it **breaks** (`ctdGaps`), and a line with such a break is dashed all along (`ctdCrosses`), with
  the chart's note saying why. Past the newest candle (and before the first) minute charts run on one interval a candle
  (`ctdEdgeTime`); hourly and longer use the average pace (`ctdStep`). Until 2026-11-30 the average was used on minute
  charts too and counted last night's gap early in the day: 24h lines on a Regular-hours 1m chart shot up or down
  ~20× too fast past the newest candle, and every other-session line was dashed.
- A trend line drawn on interval X is hidden on intervals more than 15× X (`ctdHidden`): a 1-minute line shows on 5m and
  15m, not on 1h.
- **Break and retest marks** (`trendlines.track`, on the chart's own closed candles): "Break ↑/↓" where a candle closes
  through; then "Retest held" where a later candle's wick comes back within 0.1 ATR and closes on the broken side, or
  "Retest failed".
- **Line alert** (select a line): crossing it, or break and retest, on closed candles; follows the line if moved.
- **Risk** button: shares/contracts from account size, risk % (1%), entry and stop (defaults past the nearest line).

## The line keeper (`linekeeper.py`, `scan.line_keeper`): 1m, and since 2026-11-29 1h and 4h

Every minute (web service, `alert_checks`), on watchlist + held symbols (8 at most), on settled 1-minute candles from
`live_minutes()` (last 180 candles): swing points 3 candles each side; the falling line from the top of the current leg
(≤ 45 min before the latest lower swing high) through it (magenta `#e040fb`), and the rising line under the swing lows
(cyan `#00bcd4`); ≥ 8 minutes long, only while no close has gone through. Redrawn through each new lower high (higher
low) until a candle closes through it; then kept as is (with its marks) and its first point is used up. Newest 3 per
side, none older than 6 h, and (1m only, since 2026-11-30) none **broken more than 30 minutes ago** (`BROKEN_FOR`,
counted from the close of the candle that went through, `_break`): long enough to see its break and retest, then off the
chart (its first point stays used up). Saved with the owner's lines, ids `auto1m-...`, clock `24h`; a keeper line the owner moves
or deletes is left alone forever (`logs/linekeeper.json`). The page sends the keeper lines it last saw with each save so
a stale page can't undo new ones (`merge_page_save`).

**1h and 4h keepers** (`FRAMES = {"1m": (1, "24h"), "1h": (60, "ext"), "4h": (240, "ext")}`; `LineKeeper(folder, tf)`):
the same rules with lengths in candles (leg ≤ 45 candles, points ≥ 8 apart, dropped after 360 candles), on 1-minute
candles resampled to 1h/4h over extended hours (`resample_minutes(..., 60|240, True)`, from 4:00), 14 / 30 sessions
(`server.HOURLY_SESSIONS`). Run in `alert_checks` once per closed 1h/4h candle, 4:01-20:02, on the same symbols. Ids
`auto1h-…`/`auto4h-…` (`is_keeper_id` matches any `auto<n>[mh]-`), clock `ext`, `tf` "1h"/"4h"; state per symbol and
timeframe (`"SPY|1h"` in linekeeper.json). The guard counts them as lines.

## The position guard (`guard.py`, `/api/guard`, `logs/guard.json`, `logs/guard_log.jsonl`)

Every 15 s (Sun 20:00-Fri 20:00), each Robinhood position (from `scan_state.json`) against the lines on its symbol, on
settled 1-minute closes (`b.t + 1m20s <= now`) from `live_minutes()`. Calls/long shares: the floor is the nearest
horizontal or rising line under price. Puts/shorts: the ceiling, the nearest horizontal or falling line over price.

- Events (on the newest closed candle): **EXIT** (closed through the floor; phone, high priority), **Against you**
  (closed through another floor-type line, not the nearest), **Failed break** (for a long, a close back under a falling
  line; for a short, back over a rising one: a break that didn't hold; not pushed), **With you** (closed through a line
  in the trade's favour; phone at most once per 5 min per position),
  **Target** (high/low within 0.10 of the next horizontal level ahead).
- Verdict per position: **HOLD** while the last close is on the trade's side of the floor; **EXIT** from the EXIT
  candle until a close back over that line; **NO FLOOR** without one. A **HOLD check-in** every quarter hour of regular
  hours (phone), with the floor, next level, P&L, the AI's latest read, and on an option's last day the time to the
  close (13:00 on half days) and distance to the strike.
- A pass that can't get candles records `error` ("Not checked at HH:MM: couldn't get 1-minute candles (...)") and the
  card shows it, never a made-up line status (`failed_check`).
- On the chart (`ctgLabels` → `ctGroupMarks`): one label per candle and side ("With you ×3", "EXIT +2"), hover lists
  each with its line and price; "1m " prefix on any interval other than 1m; shown only on charts of 15 minutes or less.
- The card ("Your positions", `ctgCard`) sits in the watchlist panel, not over the candles.

## The AI read on held positions (`coach.py`, `/api/coach`, `logs/coach.json`)

Every `ai_monitor_minutes` (10) of regular hours, and within 90 s after a guard EXIT/Against/With/Target, each held
symbol's chart goes to an AI (Groq free tier: `openai/gpt-oss-20b`, then `qwen/qwen3.8-27b`, each capped at 120,000
tokens/day). It gets the last hour of 1m and two hours of 5m candles, the 10 nearest lines and their stages, today's
QQE/SQZ/SR/SMC, order flow, levels, recent alerts and guard events, positions with P&L and verdict. It answers per position
favors / against / mixed with points that each cite a candle, plus patterns and watch prices.
Checked (`validate`): points citing candles not sent, wrong closes, "above/below" contradicting its own numbers, prices
outside the day's range ±2%, unheld positions, and **watch prices not in the data** are dropped (count shown). Watch
items keep only `{price, what}` (what the price is, e.g. "1m down line from 13:13"); the card adds "(price X above/below)"
from the guard's last close. The AI's own words on what crossing means are never shown (one read told a short that a
break above "reinforces bearish bias"). It describes, never advises. Lean changes go to the phone.
Groq's strict schema check sometimes turns gpt-oss's answer down (400 "Generated JSON does not match the expected
schema", e.g. missing `patterns`/`watch`; seen 2026-11-30). `OpenAIReader.read` then uses the answer Groq returns in the
error (`failed_generation`) if it has `positions` (tokens estimated), and `validate` checks it as usual; failing that, one
retry without `strict`.

## Label rules on charts (owner's rules, see 09)

- Every label must be literally true of its candle, on the candles the chart shows.
- One label per candle and side for a kind of mark; never the same name twice on one candle; never two contradictory
  names (Hammer + Hanging man). Group as "×N" (same name) and "+N" (others); the hover lists all.
- A label from another timeframe says so ("1m EXIT").
- Clutter gets an easy toolbar switch (Candle patterns switch, Nov 28).

## Front-end structure (`charts.js`)

- State: `CT = {layout, active, panels, views, replay, ...}`, saved to localStorage `ct-state-v1`. A panel:
  `{symbol, tf, type, ext, session, studies, sessions, box, reversal, lines, hl, ov: {...flags}}` (`ctPanel`).
- Load: `ctLoad(i)` → `ctRequest(p)` → POST `/api/chart-data` → `ctFill(v)` (series) → `ctPaintOverlays(v)` (labels:
  signals + candle patterns + line marks + guard marks; `v.notes` for hover) → `ctLegend`.
- Overlay toggles: `#ct-draw` menu `input[data-ov]` → `ctShowOverlay(i, k)` repaints if loaded, else reloads.
  `#ct-candles-switch` flips `ov.candles` on every panel.
- Drawings: `CtDrawings` primitive, `ctdLines(sym)`, `ctdSave`, `ctdStageLabels`. Guard: `ctgPoll` (10 s), `ctgLabels`,
  `ctgCard`, `ctgClaude*`. Alerts tab: `al*` functions.
- Shared label renderer: `ChartLabels` in app.js (`{t, price, below, name, color, room, compact}`).
- Toolbar (left to right): symbol, interval, type, session, Indicators, drawing tools, Magnet, colour, Delete line, Line
  alert, Risk, **Candle patterns switch**, Overlays ▾, layout, Replay, ... ("Alert all lines" was removed Nov 28).
