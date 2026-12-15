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

`Market.minutes` keeps **4:00-20:00 only** (since 2026-12-10): from 2026-12-07 the SIP also returns the overnight market's
candles (about 260 a night), which had put 20:00 and 00:00 candles on the "Extended 4:00-20:00" chart (SPY 4h: an
18:46 after-hours high and a 20:00 low were taken as swing points, and "Dec 7" showed twice on the time axis) and doubled
Robinhood's own overnight candles on 24-hour charts. Overnight comes from Robinhood only.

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
- **1m · 5m · 4h arrows** (since 2026-12-10, `.ct-flip` in `ctView`, `CT_FLIP`, `ctFlipStep`): every chart has a small
  bar at its right, half-way down, just left of the price scale: `‹  1m  5m  4h  ›`. `›` steps to the next longer of the
  three, `‹` to the next shorter (from another interval, the nearest one that way: 15m `‹` is 5m, `›` is 4h); clicking
  1m, 5m or 4h goes straight there. It keeps the chart's symbol, session and indicators. The interval showing is
  highlighted, and an arrow with nowhere to go is greyed out. The interval dropdown still has every interval. Hidden on
  12- and 16-chart layouts. Why: the owner, 2026-12-10, wanted to "quickly switch ... to a 5 minute chart or 1 minute
  chart back and forth" without the dropdown each time (first version: `‹ 1m` / `5m ›`), then 4h as well.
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
| `optflow` | **Options volume and big trades** (`optionflow.py`, request `option_flow`): a pane "Options volume" (calls above 0, puts below, contracts per candle) and labels for big option sweeps on the candle each began in. Minute charts up to 1h, the last 3 sessions | off |
| `profile`, `vpvr`, `tpo`, `footprint` | Session volume profile, visible-range profile, TPO (regular hours, POC, value area, IB, single prints), volume footprint | off |
| `auto` | Auto trend lines: through 3+ swing highs/lows (3 candles each side) no wick goes past, within 0.15 ATR, labelled with touches. On 1m-5m charts only through swing points from the last day's 9:30 ET open, earlier candles as their left side (since 2026-12-08, like the line keeper) | off |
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

**Audited (since 2026-12-04).** The signal audit checks every label the chart code puts on today's 1m and 5m candles
(source `cdl`, "Candle patterns" on the Audit tab) against `claims.py`'s textbook shapes, which share no code with
`formations.py`: all 74 marked kinds have a check (`test_every_candle_pattern_name_has_a_check`). The candles must
have the shape, and "after a rise/decline", "in a rise/decline" must match the 5 candles before. A full run over
every watchlist symbol and chart (1m/5m on regular, extended and 24h; 15m, 1h, 4h, 1D) on Dec 4 checked 7,321 labels.
It found 2 wrong, both Deliberation on daily charts, where one of the closes fell. Fixed: Deliberation now needs three
rising closes.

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
- **Each interval has its own lines** (since 2026-12-08, `ctdHidden`): every line with a `tf` (trend lines, horizontal
  lines and rays, yours and the keeper's) shows only on charts of exactly that interval; lines saved without one show
  everywhere. The owner: "If I switch from 1 minute to 5 minutes, the lines from 1 minute should not appear in 5
  minutes". (Before, your trend line showed on intervals up to 15× its own and horizontal lines everywhere.) A note
  under the chart counts yours from other intervals. **Line keeper lines** (`ctdIsKeeper`, ids `auto<n>[mh]-`) show only on charts of exactly their own
  interval (since 2026-11-30: 1h and 4h lines piled onto each other's charts, steep and broken). Break/Retest marks
  are shown only for lines the chart shows (`ctdStageLabels`; before, a hidden line's breaks still put labels there).
- **Candle clocks** (`trendlines.candle_clock`, `ctdCandleClock`): clock `"rth:60"` = one step per 60-minute candle of
  the regular session, the 30-minute 15:30 candle counting as a full step (4h: 9:30 and 13:30 each one step). A line on
  it is straight on that chart (zero bends, checked on the drawn points); on the time clock a regular-hours 1h line bent
  at each 15:30 candle and a 4h one zigzagged every candle. Value = `day × candles_per_day × step + k × step + fraction`,
  from `market_clock(t, session)` (holidays skipped; half days have full candle counts on the chart, post-market
  candles fill 13:00-16:00). Past either end: one step a candle (`ctdStep`), never the edge time (it would stand still
  after 16:00).
- **Break and retest marks** (`trendlines.track`, on the chart's own closed candles): "Break ↑/↓" where a candle closes
  through; then "Retest held" where a later candle's wick comes back within 0.1 ATR and closes on the broken side, or
  "Retest failed". **Line keeper lines are tracked only from when they can exist** (since 2026-12-14,
  `trendlines.known_from`): candles starting once the second swing point's candle and the `KEEPER_CONFIRM` (3, =
  `linekeeper.SWING`) candles after it have closed, on the line's own clock; and from the side the line's direction
  says price was on (down lines through highs: below; up lines: above), so a line that breaks as it's drawn still gets
  its mark. Your own lines keep their whole history. Why: on 12-14 the SPY 1m marks had "Break ↑" 11:18 and
  "confirmed" 11:19 on the 5m down line through 11:15 and 12:45 (a 1m close above where the line is drawn now, before
  the line could exist), and so never its real break at 13:05; also 13:42/13:43 on a 5m line through 15:00 and 09:50
  on a 1h line through today's 9:30 candle. The Charts tab hid those (a 5m or 1h line's marks show only on its own
  interval, `ctdStageLabels`), but the same tracker feeds the AI read's line notes (the 10 nearest lines of every
  interval on 1m candles), line alerts' break/retest conditions and the Trend line sim's live view, which got them.
- **Line alert** (select a line): crossing it, or break and retest, on closed candles; follows the line if moved.
- **Risk** button: shares/contracts from account size, risk % (1%), entry and stop (defaults past the nearest line).

## The line keeper (`linekeeper.py`, `scan.line_keeper`): 1m; 5m, 1h and 4h on regular hours (since 2026-11-30)

**Fresh every day from the open** (since 2026-12-08, `OPEN`, `TODAY_ONLY`): on each keeper's first pass of a new day
(ET) it takes its old lines off (not ones you moved) and forgets its used-up points (`"day"` in its state). The 1m and
5m keepers then draw lines only through that day's swing points from 9:30 ET (`current_lines(..., since=)`); the
candles before 9:30 still count as a swing point's left side, so the 9:31 low can be one (a first version cut them off:
at 09:38 on 12-08 the owner saw no 1m line, as the 9:31 low lacked the 3 candles on its left and 14 candles were needed
for any line). Pre-market and overnight draw nothing. A line needs two swing points 8+ minutes apart, each confirmed 3
candles later, so the first 1m line comes 10-20 minutes after the open at the earliest, later if price runs one way
without a pullback. The 1h and 4h keepers redraw from their
history (26 / 30 sessions), as an hour line needs more than a day. They run from 9:31, so their reset is at 9:31. Why:
the owner's 09:09 SPY 1m chart, full of pre-market lines and labels: "clear all this clutter and start drawing fresh
... as soon as the 8:30 a.m. begins" (Central). On 2026-12-08 at ~09:15 ET every keeper line was cleared by hand
(backups `logs/drawings.json.bak-*`, `logs/linekeeper.json.bak-*`).

Every minute (web service, `alert_checks`), on watchlist + held symbols (8 at most), on settled 1-minute candles from
`live_minutes()` (last 180 candles): swing points 3 candles each side; the falling line from the top of the current leg
(≤ 45 min before the latest lower swing high) through it (magenta `#e040fb`), and the rising line under the swing lows
(cyan `#00bcd4`); ≥ 8 minutes long, only while no close has gone through. Redrawn through each new lower high (higher
low) until a candle closes through it; then kept as is (with its marks) and its first point is used up. Newest 3 per
side, none older than 6 h, and (1m only, since 2026-11-30) none **broken more than 30 minutes ago** (`BROKEN_FOR`,
counted from the close of the candle that went through, `_break`): long enough to see its break and retest, then off the
chart (its first point stays used up). So a 1m chart shows only about the last half hour of 1m lines, never the whole day's: on 12-10 the keeper drew about 60 SPY 1m lines from 9:56 on, yet at 17:08 the owner saw only after-hours ones (the keeper runs 4:00-20:00, and on a Regular hours chart lines after 16:00 bunch up past the last candle). A broken keeper line carries its break (since 2026-12-03): `broke` (epoch of the first candle that closed through it, `_break`) and ", broke HH:MM" on its name ("Dec 2 13:55" on 5m/1h/4h), set once; the chart draws it solid to that candle and faded and dashed after it (`ctdPath(v, line, end, start)`), so a broken line isn't taken for one price is holding. Why: the owner's screenshot, a 1m up line from 08:37 through the 08:37 and 09:17 wick lows that broke at 09:23, all pre-market, ran solid through the Regular hours candles. A line you move drops `broke`; `Drawings.save` keeps it only at or after `t2`; names up to 80 characters. The chart's Break ↓/↑ marks stay on its own candles: on a Regular hours chart a line broken pre-market shows its first close through from 9:30 (09:32 there), the name the real one. Saved with the owner's lines, ids `auto1m-...`, clock `24h`; a keeper line the owner moves
or deletes is left alone forever (`logs/linekeeper.json`). The page sends the keeper lines it last saw with each save so
a stale page can't undo new ones (`merge_page_save`).

**5m, 1h and 4h keepers** (`FRAMES = {"1m": (1, "24h"), "5m": (5, "rth:5"), "1h": (60, "rth:60"), "4h": (240, "rth:240")}`;
`LineKeeper(folder, tf)`): the same rules with lengths in candles (leg ≤ 45 candles, points ≥ 8 apart, dropped after
360 candles' worth of time), on 1-minute candles resampled to **regular-hours** candles from 9:30
(`resample_minutes(..., 5|60|240, False)`: exactly the Regular hours chart's), 3 / 26 / 30 sessions
(`server.KEEPER_SESSIONS`), on a **candle clock** (above), so they're solid and straight on that chart. Run in
`alert_checks` once per closed candle of each interval, 9:31-16:02 weekdays (slot = minutes since 9:30 // step, plus a
"close" slot at 16:00 for the short last candle), and once on a restart during the session; on the same symbols. A
candle is settled at its end + 20 s, the end capped at 16:00 (`LineKeeper._end`: the 15:30 1h candle closes at 16:00).
Ids `auto5m-…`/`auto1h-…`/`auto4h-…`, `tf` "5m"/"1h"/"4h"; state per symbol and timeframe (`"SPY|1h"` in
linekeeper.json) with its `clock`: a keeper whose saved clock differs drops its own old lines (not ones you moved) and
starts again. Until 2026-11-30 the 1h/4h keepers ran on extended hours (4:00-20:00, clock `ext`): on the owner's
Regular hours charts their lines broke into dashed pieces at every night, and 1h lines showed on 4h and the other way
round ("Why the fuck is the 4-hour chart looking like this?"). The guard counts all of them as lines.
A 5m chart can show **no keeper lines** while the 1m chart has several, without anything being wrong: on 2026-12-11
the owner's 11:53 SPY 5m chart had none. SPY climbed steadily from the 10:00 low (701.79) to 711.43 at 11:30, and no
5-minute pullback low was lower than the 3 candles each side of it. That left one swing low and two rising swing
highs, so there was no line to draw, while the 1m keeper drew up lines from 10:43, 10:50 and 11:04. The same keeper
drew 5m lines that day on NVDA, AAPL and ANT. A replay of the 5m rules over 12-02 to 12-10 found 3-5 SPY lines a day,
the first at 10:30-12:15. Two-candle swings would add about one line a day but still none on 12-11; one-candle swings
roughly double the count (2 on 12-11). The owner chose to keep the 3-candle swings (2026-12-11); the guard counts
these lines, so more of them would mean more guard events.

## The position guard (`guard.py`, `/api/guard`, `logs/guard.json`, `logs/guard_log.jsonl`)

**Old data shown as now (fixed 2026-12-13).** On Sunday Dec 13 the owner's Charts tab still showed Friday's expired
"750x SPY 710 call 12-11: HOLD +$625, expires today", Friday's "today's free Groq allowance is used up", and kept
popping "Groq: AVGO mixed for short 100 AVGO", a Nov 30 read of a position long gone. Causes and fixes:
- The guard only runs while the scanner lists positions, so it never cleared its last ones: `Guard.clear` now empties
  `positions` (events kept) when the scanner has read the account and you hold nothing (`alert_checks`).
- The card says when its snapshot is over 10 minutes old ("may be sold or expired"), shows "Expired" instead of
  "Expires today" for an option from an earlier day, and dates old AI reads and check-ins (`when()`).
- `/api/coach` sends reads only for symbols the guard holds now, and drops a hold-off message once its retry time passed.
- The AI had answered AVGO twice ("against" and "mixed"); `coach.validate` keeps one answer per position, and the
  page announces a lean change only for a new read of a symbol you hold, once per position (`ctgPoll`).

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
  On each chart: the `‹ 1m 5m 4h ›` arrows (`.ct-flip`) at its right edge.

## Options volume and big trades (`optionflow.py`, since 2026-12-08)

Asked for after the owner checked TrendSpider's post about $328,000 of NVDA $145 calls (expiring Dec 11) at 9:47 ET.
Overlays ▾ "Options volume and big trades" (`p.ov.optflow`, saved with the chart); the request's `option_flow`.

- **Data**: Alpaca's option contracts (paper trading API, active and expired, paged), 1-minute option candles and option
  trades: the options tape (OPRA) as Alpaca's free plan serves it. The chart's note names it and gives the newest option
  minute ("newest 16:14 ET"), which says how late it is (the delay on the free plan wasn't measured: the market was closed
  when this was built).
- **Contracts**: calls and puts expiring from the day to 10 days after it, strikes within 12% of that day's first
  regular-hours price (NVDA ~274 contracts, SPY ~2,200). The last 3 sessions of the chart.
- **Pane**: a built-in study (`id` "optvol", `pane` "optvol"): contracts traded in each candle's minutes, calls up,
  puts down; 0 in option hours (9:30-16:15) with nothing traded, blank outside them. Legend "Calls 7,563 Puts 3,049".
- **Big trades**: prints of one contract each within 50 ms of the last are one order; filled on 3+ exchanges it's a
  **sweep**. Sweeps of $250K+ premium, the 30 biggest a day, label "Calls $329K sweep" (calls under the candle, puts
  over), on the candle the order began in or nowhere (never moved). Grouped one label a candle and side (`ctGroupMarks`,
  "+N"); the hover gives time, size, contract, price, premium, prints, exchanges, milliseconds, and says the tape doesn't
  tell who traded or whether it was bought or sold. A first version took the day's 20 biggest orders of any kind and
  missed the NVDA sweep (192 orders of $100K+ that day, many big put blocks).
- **Speed**: read in the background (2 days at once): the chart says "still reading Dec 8 ..." and fills in as it
  reloads. Each busy contract-minute ($250K+) is read print by print (SPY: ~3,000 a day, ~2 minutes). Finished days are
  saved in `logs/optionflow/` and never read again; today is read again each minute (the newest minute twice).
- Checked live on 2026-12-08: NVDA 1m, the 09:47 candle has "Calls $329K sweep", hover "4,272 Dec 11 $145 calls at
  $0.77, $328,944, 63 prints on 20 exchanges in 41 ms (a sweep)"; the pane shows calls 7,563 and puts 3,049 there.
  Not in the signal audit (`claims.py`): the labels are the tape's own numbers, not an indicator's reading.
