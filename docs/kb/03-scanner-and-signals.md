# 3. The scanner, its signals, the audit and the morning report

## The scanner (`paperbot scan`, `scanner.py`)

Reads the owner's real Robinhood account **read-only** over Robinhood's MCP server (`robinhood.py`, 7 read tools only:
accounts, equity/option positions, option instruments, equity historicals, equity/option quotes; URL in
`ROBINHOOD_MCP_URL`, sign-in with `paperbot robinhood-login`, tokens in `~/.config/paperbot/robinhood-oauth.json`), and
pushes signals to the phone. It needs no Alpaca keys and no AI, and can run beside the bot.

- `paperbot scan --live` (launchd `com.paperbot.spy-live`): scans a few seconds after each 5-minute candle closes,
  4:00-20:00 ET weekdays (`scan.sessions: [pre, regular, post]`; the last candle of each session is scanned when it
  closes). Overnight (20:00-4:00) isn't scanned. Between sessions it checks in each candle so the page shows "idle".
- Symbols: `scan.live_symbols` (`[SPY]`), changeable while running with `paperbot live-symbols add|remove|set|reset`
  or the dashboard (kept in `logs/live_symbols.json`, reread before every check). Empty = all holdings + watchlist.
  `scan.watchlist` adds symbols to every scan.
- `--catch-up` checks every bar since the open (alerts only what wasn't sent); `--no-alerts` prints only.
- Live checks between candles (`scan.tick_seconds: 10`): when price crosses VWAP, high/low of day, opening range, prior
  day high/low/close or a pivot inside the forming candle, a `LIVE` alert goes out at once ("not confirmed until it
  closes"), with a 10-minute cooldown per cross. Positions are re-read at most every 60 s.
- Output: `logs/scan_state.json` (what the dashboard draws), the journal (`logs/<date>.jsonl`, event `signal`),
  `logs/scan_chart_1m.json` (1-minute candles and order flow for the dashboard's 1m switch), phone alerts.
- After the Mac sleeps, it catches up on missed candles for the charts and log, and alerts only the latest.

Every alert says whether the signal goes **with or against** a held position (a long call or short put is bullish, a
long put or short call bearish). Against-position signals go out at high priority.

## The signals (5-minute candles, completed bars only)

`paperbot patterns` lists all 118 kinds with their group and what the scan does (alert / log only / off).

| Group | Signals |
|---|---|
| VWAP | reclaim, loss, bounce, rejection (the low or high within `vwap_touch_atr` 0.1 ATR of VWAP) |
| RSI(14) | into oversold (< 30) / overbought (> 70) and back out |
| Trend | EMA 9/21 cross, MACD (12, 26, 9) cross |
| Bollinger (20, 2) | close back inside a band; squeeze breakout |
| Support / resistance | test that held; breakouts and breakdowns with a volume check. Levels: prior-day high/low/close, pivots R1/R2/S1/S2, 15-min opening range, high/low of day |
| Candles at a level | engulfing, hammer, shooting star only at a support/resistance (VWAP too). Since 2026-11-28 a hammer needs no rise into it and a shooting star no decline (`formations.move_into`), so a candle is never both Hammer and Hanging man |
| Volume | a bar ≥ 3× the 20-bar average |
| Daily | golden/death cross (50/200), 52-week high/low |
| Classic patterns | double/triple tops and bottoms, head and shoulders (and inverse), triangles, wedges, channels, rectangles, flags and pennants; from swing points ≥ 1 ATR over 120 bars; weak on light volume |
| Candlestick | every pattern on thinkorswim's Candlestick tab plus dragonfly/gravestone doji, spinning top, tweezers, Williams fractal, ZigZag step. Reversals need a move into them (`candle_trend_atr` 0.75 ATR over the 5 bars before) |
| VWAP coil | a tight box (≥ 8 candles, ≤ 2.5 ATR tall) with flat VWAP through it on dried-up volume, then a close out of the box and past VWAP; names the shape that led in, the volume behind the break, a stop and a measured target |
| Fibonacci | AB=CD, Gartley, Bat, Butterfly, Crab, Three Drives; first held test of 38.2/50/61.8/78.6% of a ≥ 3 ATR swing |

Control: `scan.pattern_groups` (classic, candlestick, fibonacci), `scan.disabled_patterns`, `scan.log_only_patterns`
(doji, long-legged doji, spinning top, Williams fractals by default: logged, not pushed). Editable on the Patterns tab.

Noise control: crosses must close 0.2 ATR past the line (`min_cross_atr`); MACD/EMA crosses need a real swing first; the
opening gap bar reports only level breaks; 30-minute cooldown per signal family per symbol; one alert per symbol per scan.

## The bigger picture (`context.py`)

Each signal is checked against the last `scan.context_minutes` (3 h) of 5-minute candles and 15-minute candles. Evidence
scores: weight 3 a broken chart pattern still holding; weight 2 a head and shoulders or triple top/bottom still forming,
and swing structure (lower highs/lows or higher highs/lows); weight 1 a forming double top/bottom, the 15-min EMA trend,
MACD, 15-min RSI past 70/30, price vs VWAP, and (with order flow on) a clear 3-hour CVD trend. Score ≥ 3 either way =
bullish/bearish. A signal **conflicts** when a weight-2+ factor or the score points the other way: with
`context_mode: warn` the alert says "against the bigger picture" with reasons, at high priority. "Forming" warnings go out
when price first closes within 0.5 ATR of a forming top/bottom's neckline.

## Order flow (`orderflow.py`)

Reads the trade tape: footprint, delta, CVD, absorption, stacked imbalances, exhaustion, divergence, two setup models.
Feeds the AI prompt, the bot's setup alerts, the scanner's charts (delta/CVD panel under each dashboard chart) and a check
on every chart signal: **agrees / disagrees / mixed** from the signal candle's delta and the last 3 candles' CVD. With
`orderflow.check_mode: filter` (this repo) a signal or LIVE cross that order flow disagrees with becomes log only. Off in
the code's defaults; on here for practice. On the free IEX feed it matched the real tape poorly (1 of 20 setups in a week);
real use needs `orderflow.feed: sip` (paid). `paperbot orderflow SPY --date ... --detail` studies a past session.
`docs/ORDERFLOW.md` has the rules and results.

## Display-only overlays (drawn on charts, never alerted or traded)

- **QQE** (`qqe.py`): smoothed RSI crossing its volatility line, TradingView "QQE signals" defaults (RSI 14, smoothing 5,
  factor 4.238): "QQE Long" / "QQE Short".
- **S/R breaks** and **squeeze** (`overlays.py`): pivot levels and the candles that break them (wick or volume breaks,
  overnight gaps marked), and Bollinger/Keltner squeeze releases in the direction of momentum.
- **Smart money** (`smc.py`, from LuxAlgo's published SMC rules): BOS/CHoCH on two scales, order blocks, equal
  highs/lows, strong/weak highs and lows, premium/discount zones, fair value gaps.
- On the dashboard and on minute charts up to 30m these are worked out from **regular-hours** candles, so the same
  signals land on the same candles on every chart.

## The signal audit (`paperbot audit --live`, `signal_audit.py`, `claims.py`)

Separate read-only process (launchd `com.paperbot.audit`), once a minute while the scanner's sessions run. For every
signal (the scanner's, its live crosses, and the QQE/S/R/Squeeze/SMC and candle-pattern labels on 1m and 5m charts):
1. **Is it right?** Re-derived from freshly downloaded candles cut at the signal's candle, from its textbook definition,
   without the code that made it (`claims.py`). Missed signals and labels that disappear are reported too.
2. **Does a second source agree?** 16 minutes later on Alpaca's full-market (SIP) candles.
3. **What happened next?** Move after 15 and 30 minutes.
Results: Audit tab, chart tooltips, `logs/audit/<date>.json`, `logs/audit_state.json`; a wrong signal alerts the phone
(≤ 10/day). Rule from the owner: every label must be literally true of its candle (a level "tested" must have been
reached), and new indicators get a check in `claims.py`.
Candle-pattern labels (`cdl`) are worked out with the chart's own code (`formations.candles_by_bar`, the same 30-candle
window) on the audit's candles. Each label is checked once by `signal_audit.candle_faults` → `claims.faults`. A label
that no longer comes out is "changed". The second source and "what came next" work as for the other labels. A new
candle pattern needs a shape in `claims._bullish_shapes` (or `_plain_shapes`, `_UPSIDE_DOWN`), or the test fails.

## The morning report (`outlook.py`)

At 10:00 AM **Central** on trading days (`daily_report` in config: symbols, time) the web service runs
`paperbot outlook --morning`; the Report tab shows it with a page alert. From 180 days of 4-hour candles around the
clock: swing highs/lows on three timeframes, last session's high/low/close, overnight range, pivots, 20/50 EMA, 200
SMA, round numbers, trend lines; levels several of these share merge. It gives the support to hold, bullish and
bearish scenarios with each level's reason, and while open, whether the support held and which targets were reached.
`paperbot outlook --at 2026-11-25T11:00` makes one as of then. Saved in `logs/reports/`. It describes scenarios, it
doesn't predict: on 244 past SPY mornings the support held to the close 58% of the time vs 59% for random levels.
