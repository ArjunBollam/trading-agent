# 6. Trend line sim (added 2026-11-28)

Tests the trend line strategy from RdY Investments' Instagram reel "Understanding Trend Lines in Trading" (2025-10-25,
14:48 long, `instagram.com/reel/DQOWDeplWWj`) on SPY 1-minute candles with 0DTE options, and replays it like a video.
Paper only. Code: `paperbot/tlsim.py` (engine, data, backtest, live), `paperbot/web/static/tlsim.js` (page),
`tests/test_tlsim.py`.

## What the video teaches (watched frame by frame)

- 0:28-3:30 intro: Setup #1 buy at a rising line's touch (bounce); Setup #2 buy after breaking a falling line; "we can't
  just blindly enter a trade every time price touches or breaks a trendline": confluences are price action, stochastic,
  breakout, market structure.
- 3:40-6:36 **how to draw**: step 1 identify **major** swing points; step 2 connect at least 2 (rising under higher lows,
  falling over lower highs), touching wicks or bodies, **whichever gets the most touch points**; more touches = stronger;
  "trendlines should be treated as areas/zones, NOT fixed lines".
- 6:38-10:54 **"High winrate trend line strategy"** (bounce): step 1 a valid line; step 2 wait for the entry signal:
  (1) price hits the line area, (2) Stochastic crosses into oversold, (3) crosses back inside → BUY. Stochastic custom
  settings %K length 5, %K smoothing 3, %D smoothing 3. Long example R:R 1.01 (stop under the touching wick); short
  example (falling line + overbought, extra confluence of a horizontal resistance) R:R 2.01, stop above the touching
  candles.
- 10:56-11:42 warning: entering on a plain break is a "false breakout" risk; "a way to avoid this" →
- 11:46-14:48 **"Trend line breakout strategy"**: 1 find an existing trend line; 2 market structure: trend momentum
  weakening (lower lows, then a **higher low**; earlier breaks without it "were not valid entry points"); 3 a candle
  breaks out and **closes above** the line ("broke out well above") → BUY; stop at the "trend line break" level; target
  **2x**. Mirrored short: rising line, higher highs then a lower high, close below → SHORT, 2x.

## The rules as coded (`Params` in tlsim.py)

- Swing point: lower low (higher high) than the **5** candles each side, known only once those closed.
- Line: through 2 swing points from the last **150** minutes, support rising / resistance falling, wick or body; valid
  while no candle closes beyond it by more than the zone (**0.15 × ATR14**); touches = swing points within the zone.
  Drawn: the valid line with the most touches, then the newest 2nd point, then the longest. Re-chosen each candle;
  records when each line was drawn, replaced, broken or expired (`LineRec`).
- **A, bounce** (entry at the close of candle i): price reached the line zone within the last 5 candles (after the line
  was drawn); Stochastic %K crossed back above 20 (`K[i-1] < 20 <= K[i]`); close above the line. Stop =
  min(lowest low of those candles, line) − 0.01. Short: falling line, %K back below 80, stop = max(highs, line) + 0.01.
- **B, breakout**: current falling line; the second-to-last swing low since the line's start is the lowest, the last
  one higher (higher low); a **green** candle closes above line + zone. Stop = line − 0.01. Short mirrored (lower high,
  red candle below a rising line).
- Chosen here (not in the video): entries on candles closing 9:45-15:30, flat by 15:55 (half days: 30/5 min before the
  close); one trade at a time per strategy; risk ≥ $0.05; stop and target in one candle = stop; a gap past the stop or
  target fills at the open; targets rounded to the cent and that exact price is used.
- Variants: `A1` bounce 1:1, `A2` bounce 2:1, `B2` breakout 2:1, `C` break and retest on keeper lines, `T` Tori
  Trades (break and retest on auto lines).

## C and Tori Trades (added 2026-11-28, `run_c` in tlsim.py)

Asked for so the Charts tab's own method could be measured in dollars. Both use the Charts tab's code, not copies:
- **C**: lines from the line keeper (`linekeeper.current_lines` with its keep / redraw / used-first-point lifecycle,
  replayed minute by minute on the regular session's candles); `day_json` key `klines`, marks `kmarks`.
- **T, "Tori Trades"** (the owner's name for it; the YouTube video is by Tori Trades): lines from the Auto trend lines
  overlay (`trendlines.auto_lines`: 3+ swing points, 3 candles each side, no wick past, 0.15 ATR, top 3 per side),
  recomputed when a new swing point is known, on the last 150 minutes; keys `alines`, `amarks`.
- **Entry** (both): `trendlines.track` on each line over the candles closed so far; a "Retest held" on the newest candle
  buys a call (break up) or put (break down) at its close, inside entry hours, one trade at a time, not on the candle
  the last trade closed on.
- **Exit** (both): the guard's rule. Floor for a call = the broken line plus rising lines under the previous close (a
  put mirrored); the nearest (rounded to the cent, as shown) is the stop; a close through it exits at that close
  (`why: "line"`); it trails (`trade.trail` = [[t, level]]). No target (`target: null`). 15:55 at the latest.
- Why they lose: the tracker allows a retest the very next candle, the floor is a few cents away (median 9¢), so most
  exits are small losses that spreads and decay make bigger; wins are larger (avg +$48 / +$68) but rarer (27% / 19%).
- Page: the C and Tori Trades entries in the strategy dropdown draw their own lines and Break/Retest marks, and the
  trailing stop as a red step line ("stop X (trails)").

## Candle sizes (1m, 5m, 1h; since 2026-11-29)

`TFS = {"1m": (1, 0), "5m": (5, 2), "1h": (60, 15)}`: minutes per candle and earlier sessions to warm up on. The day's
1-minute candles plus the warm-up sessions' are resampled from 9:30 (`to_step`); `run_day(bars, p, close, step)` runs on
them, trades only on the last day, entries on candles **closing** 9:45-15:30. Positions on the chart are on the
regular-hours clock (`rth_minutes`, `day_json["x"]`, line `i1` + per-minute `slope`) so lines across nights keep their
slope; C and Tori Trades use clock `rth` and the keeper's `step`. Options are priced on the option's candles of the same
size (`chains_to_step`). Files: `days/<date>.json` (1m), `days/<date>-5m.json`, `-1h.json`; `summary.json["tfs"][tf]`
(top level = 1m); live: `live-<date>[-tf].json`; API `?tf=`. The page has a 1m/5m/1h/4h selector. The page shows and plays
**only the chosen day** (`tlDayOnly` in tlsim.js cuts the warm-up candles off; lines that started earlier keep their
regular-hours anchor `x1` and are drawn from the left edge), so a day starts at its 9:30 candle and you can trade from it.

| 40 days | 5m trades, win, options | 1h |
|---|---|---|
| A1 | 22, 45%, −$130 | 1, −$16 |
| A2 | 20, 40%, +$104 | 1, −$16 |
| B2 | 36, 28%, −$226 | 2, +$30 |
| C | 64, 36%, **+$662** | 0 |
| T | 54, 28%, **+$979** | 4, +$142 |

The independent audit checked all 5m and 1h trades too (candles re-aggregated from raw minutes, line positions on the
trading clock): no differences. Page fixes the same day: playing no longer resets your zoom (Follow only slides the
view at your width), a live refresh and the Follow box keep the zoom, and a slow older request can't overwrite a newer
one (`TL.seq`).

## Manual mode (since 2026-11-29)

The mode select (`#tl-mode`: "Auto: the strategy trades" / "Manual: you trade"). In Manual, `tlTrades()` returns your
trades (`TL.mine`, localStorage `tl-mine-<date>-<tf>`), so the strategy's trades are hidden while its lines and
Break/Retest marks still draw. Buttons and keys: Buy call (C), Buy put (P), Close (X), optional Stop/Target (SPY
prices, validated on the right side). Your entries: any candle of the day from the first one (9:30) until the 15:55 close-out
(the strategies' 9:45-15:30 window is theirs only); `tlWatchMine` closes at the stop or target when a played candle reaches it (at the open past it), or at
15:55 (half days: 12:55, `rules.flat_at`). Open means open **on the candle on screen** (`tlOpenMine`: not closed and bought at or before it). Stepping back before one of your exits takes it back (`tlRewindMine`, every render): the trade is open again there, so Close sells it at that candle and playing on closes it again; before an entry it doesn't exist yet, and Buy there is refused while you have a later trade that day (play past it, or Clear my trades). Why: on Nov 27 (half day) a put bought at 12:05 closed itself at 12:50; stepped back to 12:45 the chart showed it open but the panel said "No open trade" and Close refused (owner's screenshot, 2026-12-01). Prices come from `GET /api/tlsim/price?date&tf&t&right&spy&kind=entry|exit[&level][&strike]`
(`tlsim.manual_price`: option close on that candle +1¢ to buy, −1¢ to sell, or `option_at_exit` with a stop/target
level; today: the live quote, ask to buy and bid to sell). 4h candles were added for it (`TFS["4h"] = (240, 30)`:
two candles a day, 9:30-13:30 and 13:30-16:00; the strategies make no 4h trades in 40 days, the lines are there).

## Option pricing

1 contract, 0DTE, strike = nearest dollar to the entry (the next strike if that one has no price), call for buy,
put for sell. Alpaca 1-minute option candles (real trades): entry at the option's close on the entry minute (or the last
trade within 3 min); exit at an estimate of its price **when SPY reached the stop/target** inside the exit minute: the
level's place in SPY's high-low range that minute mapped onto the option's range (call with SPY, put against it); a gap
exit uses the option's open; an end-of-day exit its close. $0.01 each way for the spread. Why not the minute's close: it
showed a stopped call in profit after SPY bounced back within the minute. Alpaca's option feed has gaps (e.g. every
contract missing 14:16-14:24 on Nov 25); a trade in a gap has no option price and isn't counted in dollars.

## Backtest (`paperbot tl-sim [--days 40] [--end YYYY-MM-DD]`, or "Trend line backtest" on the Paper bot tab)

Writes `logs/tlsim/days/<date>.json` (bars, stochastic, lines, signals, trades per variant), `logs/tlsim/summary.json`,
and caches raw data in `logs/tlsim/cache/<date>.json` (SPY SIP minutes + option candles). Results, Oct 2 - Nov 27, 2026
(40 days, 1 contract per trade):

| Strategy | Trades | Win rate | Options | SPY points |
|---|---|---|---|---|
| A bounce 1:1 | 150 | 49% | +$190 | +7.58 |
| A bounce 2:1 | 143 | 37% | +$800 | +18.09 |
| B breakout 2:1 | 147 | 35% | −$394 | −3.53 |
| C break and retest (Charts tab lines) | 401 | 27% | −$618 | +2.58 |
| T Tori Trades (auto lines) | 245 | 19% | −$959 | −3.21 |

An independent script walked all 440 trades through the raw candles and option bars (entry candle, Stochastic cross,
line side, stop/target, exit candle, option prices and P&L), and the 646 C/T trades (entry close, the exit walked
against the recorded trailing floor, option prices): no differences; no stop shows a profit, no target a loss.
40 days is a small sample.

## The page (Trend line sim tab, `tlsim.js`)

- Pickers: strategy (A1/A2/B2, default A2), day (each with its trade count and P&L, or "Today, live").
- Player: ⏮ first, ⇤ previous trade, ◀ back a candle, ▶ Play/❚❚ Pause, ▶ forward, ⇥ next trade, ⏭ last; speed 1× to 30×
  candles a second; Follow (keep the newest candle in view); a slider to any candle. Keys: Space, ←/→ (Shift = 10),
  Home/End. Buttons don't take focus (so Space toggles once).
- Chart: candles up to the playhead; lines as known at that candle (green rising, red falling, circles on touches as they
  became known, "N touches"; a broken line dashed grey for 20 minutes); Stochastic %K/%D with 20/80 lines; BUY call /
  BUY put arrows; green target and red stop boxes from entry to exit; exit circles with the dollars.
- Caption: what happened on this candle, in words (line drawn with its swing points, line broke, entry with contract and
  price, exit with option dollars); otherwise the open trade's status. Side panel: backtest summary (click a row to switch),
  the day's trades (click to jump), "What happened" log (click to jump), "How it works".
- Data: `/api/tlsim`, `/api/tlsim/day?date=`, `/api/tlsim/live` (polled every 15 s in live mode; follows the newest
  candle when the playhead was at the end).

## Live paper simulation

The web service's `alert_checks` thread calls `server.tl_live` once a minute 9:31-16:02 ET on trading days:
`tlsim.live_step` runs the engine on today's closed regular-hours candles (`live_minutes`), opens a trade when a signal
lands on the newest closed candle, closes it with the stored stop/target, and prices each at the option's latest quote
(Alpaca indicative feed): bought at the ask, sold at the bid. State: `logs/tlsim/live-<date>.json`. Nothing is ordered.
`live_view` gives the page today's lines/signals (recomputed) plus the trades as they were taken live. A weekend replay
of Friday's minutes took the same trades at the same minutes as the backtest.

## Lower-wick scalp (`paperbot/wicksim.py`, 2026-12-15; research only, places no orders)

The owner's idea: a 1-minute candle makes a long lower wick at an extreme low; buy just above the low, sell a little
higher inside the same candle. `python -m paperbot.wicksim --days 60 [--end YYYY-MM-DD]` replays SPY's real trades (SIP)
second by second and buys one at-the-money 0DTE call 1 second after the rule holds, at real option trades (OPRA). Rules
(no look-ahead): new low under the last 20 candles; `JUST_ABOVE` = fell 0.5 ATR from the open and is 0.15 ATR off the
low; `WICK_FORMED` = wick at least 0.5 ATR and twice the body; 10+ seconds left. Targets 1, 5, 10, 25, 50 cents (the
owner wrote "0.5 cents"; options move in whole cents), with and without a stop at a new low. Two fills: careful (pays
the entry second's highest trade, sells at its lowest, a target needs a trade a cent beyond) and best case (last trade
seen, target on touch). Past option quotes aren't available from Alpaca. No fees.

**Result, 60 sessions to 12-14, 2,241 signals: it loses.** All 20 careful combinations lose (about -$1.07 to -$1.73 a
contract); best case 19 of 20 lose, the other makes +$0.13 a contract (t 0.4: noise among 40 tries). Without a stop, a
1-cent target wins 63-86% of trades, but makes $1 a contract at the target against an average loss of $7 to $9. Why: at the `JUST_ABOVE` entry the low holds to the candle's
end only 38% of the time, and SPY's average move from entry to the candle's close is -$0.01. Finished candles look great
(344 with a long lower wick at a 20-minute low closed $0.31 above it on average) only because the low is known then; by
the time the wick shows, price is already $0.24 above it. Checked: rebuilt candles equal Alpaca's on 390 of 390 minutes
(12-14); separate code found the same 2,241 signals and the same fills. Files: `logs/wicksim/` (62 MB).
