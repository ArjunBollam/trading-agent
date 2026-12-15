# paperbot

**An AI options-trading agent and a real-time chart-signal scanner, with a live web dashboard.**
Paper trading only: no real money is ever at risk.

![SPY on a 1-minute chart with QQE, squeeze, support/resistance and smart money signals](docs/screenshots/chart.png)

*SPY on a 1-minute chart, Nov 25, 2026: QQE (green and red) and squeeze (purple) signals on the candles that
triggered them, smart money structure (BOS, CHoCH, equal highs and lows), demand zones in blue, VWAP in yellow, and
the order-flow panel underneath: every candle's delta (bars) and the session's cumulative delta (blue line).*

## Highlights

- **The AI proposes, code decides.** Each cycle is a LangGraph state graph: preflight, protect,
  snapshot, research with tool calls, decide, execute, report. The LLM returns JSON trade
  proposals; plain Python checks each one against hard risk limits, places the orders and runs
  every exit. The prompt never enforces a limit.
- **116 chart patterns, scanned live.** 24 classic (head and shoulders, triangles, flags, wedges,
  double and triple tops and bottoms), 78 candlestick and 14 Fibonacci patterns, plus VWAP, EMA,
  MACD, RSI, Bollinger band and pivot events. Runs on every 5-minute candle, with live price checks
  every 10 seconds.
- **Order flow from the trade tape.** Footprint bars, delta, cumulative delta and volume profile,
  used to spot absorption, stacked imbalances, exhaustion, divergence and failed breakouts
  ([docs/ORDERFLOW.md](docs/ORDERFLOW.md)). Every chart-pattern signal also gets a second
  opinion from the tape: order flow agrees, disagrees or is mixed, and with
  `orderflow.check_mode: filter` a signal the tape disagrees with stays off your phone.
- **QQE Long and QQE Short labels.** The QQE signal (a smoothed RSI crossing its volatility line, with the
  same RSI 14 / smoothing 5 / factor 4.238 settings as TradingView's "QQE signals" script) is drawn on
  every chart as its own labels, separate from the scanner's signals. Display only: never alerted or traded.
- **Support / resistance breaks and squeezes.** Two more popular TradingView ideas, drawn the same way: pivot
  levels with the candles that break them, and the release of a Bollinger / Keltner squeeze in the direction of
  momentum. Each has its own on/off box. Written here from their published rules; display only.
- **Smart money concepts.** Market structure on two scales (BOS and CHoCH), order blocks, equal highs and lows, strong
  and weak highs and lows, premium and discount zones, and fair value gaps, each with its own box. Written here from
  the published rules of the most-boosted script found on TradingView; display only.
- **One chart, full page.** The corner icon on any chart (or its name) shows it alone: candle prices and indicator
  readings at the top left, the countdown on the price label, quick ranges and a symbol switch. Esc goes back.
- **1-minute and 5-minute charts.** A 1m / 5m switch above the charts changes every chart at once: the
  candles, RSI, trend, QQE, S/R, squeeze and smart money drawings, and order-flow panel. Signals and alerts stay on the scanner's own candles.
- **A morning report every trading day.** At 10:00 AM Central the page alerts and opens a 4-hour chart
  with the support to hold, bullish and bearish scenarios, and every level with the reason it's there. While open,
  it shows live whether the support held and which targets were reached.
- **Every signal audited, live.** A separate checker works out each signal again from the candles, compares
  them with a second data source and flags anything wrong or missed within a minute.
- **A TradingView-style charting workspace.** Seconds to months, ticks and ranges; Renko, Kagi, point & figure,
  line break, Heikin Ashi and volume candles; 41 indicators that can run on each other; volume profiles, TPO and
  a footprint; formula charts like SPY/QQQ; bar replay; up to 16 charts; watchlists; CSV export; trend-line drawing
  with break-and-retest tracking; and alerts on price, any indicator, a drawn line or several conditions at once, for
  a symbol or a whole watchlist.
- **Trend lines drawn for you.** Every minute, on your watchlist and the symbols you hold, the line keeper draws the
  current 1-minute falling line through the lower highs and rising line under the higher lows, redraws them as new
  swing points form, and marks each break and retest on the candle that did it.
- **Your positions, watched against the lines.** Every 15 seconds the position guard checks each Robinhood position on
  1-minute closes: "With you" when a candle breaks a line in your favour, "Against you", "EXIT" when the line under the
  trade (over it, for a short or puts) breaks, "Target" near the next level, and a HOLD check-in every quarter hour of
  regular hours. One
  label per candle ("With you ×3" when it crossed three lines), on the chart and to your phone. Information only: it
  never places an order.
- **Candle patterns on every chart.** Engulfing, harami, marubozu, hammer, shooting star and the rest, on each closed
  candle of the chart's own interval, found with the scanner's rules. Hover a candle to read each one; one **Candle
  patterns** switch in the toolbar hides them all.
- **An AI read on what you hold.** Every 10 minutes of regular hours (Groq's free tier by default), an AI says what in the
  chart is going for and against each position. Its points are checked against the candles, and any that don't hold
  up are dropped.
- **Context-aware phone alerts.** Each signal is checked against the slower trend and key price
  levels, then pushed to your phone, flagged when it goes against a position you hold.
- **Any LLM, with automatic fallback.** Claude, Grok, Groq, Gemini or OpenRouter. When one model
  hits its rate limit or daily token budget, the next one answers.
- **Built to be trusted.** Kill switches, a daily loss limit, runaway-order protection, a journal
  of every decision, order and fill, and 695 tests that run against a fake broker and scripted AI
  replies.

**Tech:** Python 3.13 · LangGraph · Anthropic and OpenAI-compatible APIs · Alpaca API ·
Starlette · TradingView Lightweight Charts · pytest · macOS launchd

It only trades Alpaca's paper (simulated) account, for short-dated options on SPY, QQQ, AAPL, MSFT
and NVDA. There is no live-trading code path: the broker adapter always builds the paper client,
checks that it points at `paper-api.alpaca.markets`, and refuses live keys (they start with `AK`).
The design follows Autobelay's (see [below](#autobelays-gaps-and-what-this-build-does-instead)).
Nothing here is financial advice, and no signal has a proven edge.

## Screenshots

**Charts: your position against the lines.** SPY on a 1-minute chart, Nov 27, 2026, with a short position. The line
keeper drew the cyan rising line from 13:39 and the magenta falling line from 13:13. At 13:53 one candle closed below
three lines, in the short's favour: one label, "With you ×3". A minute later it closed back over the line above the
trade: "EXIT +2". Around them: Break and Retest marks, QQE signals and candle patterns, with the **Candle patterns**
switch in the toolbar. (The positions card with the holdings and P&L is hidden in these screenshots. This one shows
the 24-hour chart before Nov 28, when its daytime candles, and the guard's, were Robinhood's; both now use the whole
market's from 4:00 to 20:00.)

![SPY 1-minute chart: the line keeper's trend lines, With you ×3 and EXIT +2 from the position guard, break and retest marks, QQE and candle patterns](docs/screenshots/charts-position.png)

**Candle patterns, read on hover.** Every closed candle's patterns on the chart's own interval. Hovering QQQ's 15:41
candle lists both: a bearish marubozu and a bearish engulfing after a rise.

![QQQ 1-minute chart with candle pattern labels and the hover legend listing a bearish marubozu and a bearish engulfing](docs/screenshots/charts-candles.png)

**Up to 16 charts.** Each with its own symbol and interval: QQQ on 1 and 5 minutes, MSFT and SOXL on 5, with QQE,
squeeze and candle-pattern labels.

![Four charts: QQQ 1-minute and 5-minute, MSFT and SOXL 5-minute, with QQE, squeeze and candle pattern labels](docs/screenshots/charts-grid.png)

**Morning report.** The support to hold, the bullish and bearish scenarios with each level's reason, and a
4-hour chart with its moving averages, trend lines and zones. Targets are ticked off as price reaches them.

![Morning report: SPY's support to hold, scenarios and the 4-hour chart](docs/screenshots/report.png)

**Signals.** Every signal of the day: chart patterns, order-flow setups and indicator events. Each row says
what happened and whether it goes with or against your position.

![Signals: every signal with what happened](docs/screenshots/signals.png)

**Audit.** Every signal checked again, once a minute: right, wrong, missed or loosely worded, whether the
full-market candles agree, and what price did in the next 30 minutes.

![Audit: every signal checked, by indicator](docs/screenshots/audit.png)

**Paper bot.** The control panel for the AI trading agent: kill switches and one-click commands.

![Paper bot: kill switches and commands](docs/screenshots/paper-bot.png)

## Quick start

```bash
python3.13 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp .env.example .env        # add Alpaca paper keys, one AI provider key, NTFY_TOPIC
```

Pick the AI with `llm.provider` in `config.yaml` (see [Choosing the AI](#choosing-the-ai)).

1. (This setup uses Telegram since 2026-12-14: ntfy.sh's free tier stops at about 250 messages a day. For Telegram, put
   `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env` and set `alerts.provider: telegram`; see docs/kb/07.)
   Install the **ntfy** app on your phone and subscribe to the topic you put in `NTFY_TOPIC`.
   Topics on ntfy.sh are public, so use a long random name (`openssl rand -hex 16`).
2. Send a test alert: `.venv/bin/python -m paperbot test-alert`
3. Run the pre-open checklist: `.venv/bin/python -m paperbot preflight`
4. Rehearse a full cycle on real data, any time (a dry run, never trades): `.venv/bin/python -m paperbot rehearse`
5. Run it for real (paper): `.venv/bin/python -m paperbot run`

Run the tests with `.venv/bin/python -m pytest`. They use a fake broker and scripted AI replies, so they
need no keys or network.

## How it works

Two loops run in one process ([runner.py](paperbot/runner.py)):

| Loop | Every | Uses the AI? | Job |
|---|---|---|---|
| Watcher | 30 s | No | Loss limit, losing streak, stale orders, code exits, broker stops, setup alerts, phone commands |
| Decision cycle | 15 min | Once per cycle | Ask the AI for proposals, then send them through the risk gate |

The decision cycle runs in a worker thread, so the watcher keeps protecting positions while
the AI thinks. Order placement in both loops is serialized by one lock.

### The decision cycle, step by step ([graph.py](paperbot/graph.py))

```
preflight → protect → snapshot → research ⇄ tools
                                    ↓
                                  decide → execute → report
```

Any step can end the cycle early. It then jumps straight to `report`.

1. **preflight.** Checks the kill-switch files, that the market is open, that the time is inside
   09:45–15:45 ET, and (if set) that the account number matches `config.yaml`.
2. **protect.** Runs the same code-only protection pass as the watcher
   ([protect.py](paperbot/protect.py)). If the daily loss limit is hit, it sells everything and
   halts for the day. If any code exit fired, the cycle ends, because the AI's snapshot would
   already be stale.
3. **snapshot.** Pulls account, positions, orders, underlying prices, intraday features
   computed by code from today's 1-minute bars ([features.py](paperbot/features.py)), and 12
   near-the-money contracts per underlying (6 on Groq) ([research.py](paperbot/research.py)). It builds the prompt
   ([prompt.py](paperbot/prompt.py)), which includes the remaining loss budget and the reason
   each position was opened. If no new entries are allowed and nothing is held, the AI isn't
   called.
4. **research ⇄ tools.** The AI gets five read-only tools: bars, stock snapshot, option chain,
   option quotes and news. It can make up to 6 tool calls (2 on Groq). After that the next
   request sets `tool_choice: none`, which forces a final answer. Each provider's request format
   lives in [llm.py](paperbot/llm.py); the graph doesn't know which one it's talking to.
5. **decide.** The answer is validated with Pydantic against the decision schema. A refusal, a
   truncated answer, or JSON that doesn't validate all mean **hold**.
6. **execute.** Re-checks the kill switch, because someone may have halted while the AI was
   thinking. Each proposal then goes to the order funnel.
7. **report.** Writes everything to the journal and sends phone alerts.

### The order funnel ([orders.py](paperbot/orders.py))

This is the only module that places or cancels orders. A test fails if any other module calls
`submit_order`, `cancel_order` or `close_all`.

- It fetches **fresh** broker state and a fresh quote right before each order. Prices from the
  snapshot are never used.
- Every order goes through `RiskGate.check()` ([risk.py](paperbot/risk.py)), which rejects and
  never resizes. The checks are: universe, option-only, qty cap, DTE 2–14, entry cutoff,
  blackout windows, quote no older than 60 s, spread ≤ 12%, limit ≤ ask, one working entry per
  contract, max positions, max $ per position, entries per day, 5-min cooldown between entries,
  no new entries after 3 losing trades in a row, re-entry cooldown, risk to stop ≤ 0.5% of
  equity, remaining daily loss budget, and buying power. Sells can only sell what you hold,
  minus what is already in resting sells.
- Every sell is sent with `position_intent=sell_to_close`, so a sell can never open a short.
- Client order IDs are deterministic per cycle (`pb-entry-20261026T1040-<hash>`), so a retry
  can't fill the same order twice.
- `flatten_all()` is the one path that skips the gate, because it only closes positions.

### The kill switch ([risk.py](paperbot/risk.py))

The kill switch is a set of files in `logs/`, read straight from disk on every tick:

| File | Effect | How to set it |
|---|---|---|
| `HALT` | The AI stops opening trades. Exits and broker stops keep running. | `paperbot halt`, or send `halt` from your phone |
| `HALT_ALL` | Everything stops, exit management included | `paperbot halt --all` |
| `HALT_<date>` | Same as `HALT` for the rest of the day | Set automatically by the loss limit, or `paperbot flatten`, or send `flatten` from your phone |

`paperbot resume` clears `HALT` and `HALT_ALL`. It leaves a daily halt alone.

### Phone alerts and commands ([notify.py](paperbot/notify.py))

You get an alert for every entry and exit, the daily loss limit (urgent priority), order errors,
failed AI calls, and a summary after the close. Set `NTFY_CONTROL_TOPIC` to control the bot
from your phone by publishing one of these words to that topic:

- `halt`: the AI stops opening trades
- `flatten`: close everything and halt for the day
- `status`: reply with equity and positions

Phone commands can only make the bot safer. Resuming, or anything that opens a trade, has to be
done on the machine. Telegram works too (`alerts.provider: telegram`). With Telegram, only
messages from your own chat ID are accepted. An alert that fails to send is logged and never
stops trading.

## Autobelay's gaps and what this build does instead

| Gap in Autobelay | Fix here | Where |
|---|---|---|
| Stops were checked only every 10 min and weren't orders at the broker, so a fast drop could blow past −40%. | Every position gets a real **GTC stop order at Alpaca**, re-checked and resized on every watch tick. Code exits run every **30 s** instead of every 10 min, and keep running while the AI is thinking. | [protect.py](paperbot/protect.py), [watcher.py](paperbot/watcher.py) |
| The 2% daily loss limit was a target, not a ceiling, because it was checked only between cycles. | Checked every 30 s. On top of that, a new entry is allowed only if its worst-case loss (premium × stop %) fits in **what's left of today's loss budget** after the current drawdown and the open positions' distance to their stops. | `RiskGate.remaining_risk_budget` in [risk.py](paperbot/risk.py) |
| Churn guard disabled (`min_hold_minutes: 0`). | Config validation **refuses** values that disable a limit (min hold 0, `close_at_dte ≥ min_dte`, …). Min hold is 20 min, and there's a 30-min re-entry cooldown per underlying. Code exits ignore min hold, so protection is never blocked. | [config.py](paperbot/config.py) |
| New buys were market orders, which cost money on wide spreads. | Entries are **limit orders** at mid + 20% of the half-spread, priced on a fresh quote, never above the ask. Spread is capped at 12%, and unfilled entries are cancelled after 5 min. Exits start as a limit at the bid. If that hasn't filled after 60 s, the next attempt is a market order. | `OrderFunnel.enter/exit` in [orders.py](paperbot/orders.py) |
| Fragile JSON parsing (a regex from the first `[` to the last `]`). | API **structured outputs** with a strict schema, then Pydantic validation. Anything that doesn't validate means hold. | [prompt.py](paperbot/prompt.py), `decide` in [graph.py](paperbot/graph.py) |
| Retry dedupe IDs were per second, so a retry in the next second could double-fill. | IDs are derived from the cycle slot and the order details, so a retry anywhere in the same cycle is rejected by Alpaca. | `client_order_id` in [orders.py](paperbot/orders.py) |

A few other hardening changes:

- **Orphan sells are cancelled.** A stop left behind for a position that's gone could otherwise
  open a short.
- **One instance at a time**, enforced by a lock file.
- **Live keys are refused**, and the trading client's URL is checked at startup.

## Research-driven additions

I researched what works and what fails in AI and intraday trading, including scalping, and
turned it into the questions and fixes below. [docs/RESEARCH.md](docs/RESEARCH.md) has the
evidence and sources. The short version: most day traders and 0DTE option buyers lose money,
published LLM trading results are weak, and the patterns with evidence behind them are small and
eaten by costs. So these changes are about **measuring honestly and limiting damage**. None of
them makes profit likely, and none of this is financial advice.

| Question | What changed |
|---|---|
| Is it making money? | `paperbot report` rebuilds every round-trip trade from broker fills: P&L, win rate, expectancy, profit factor, longest losing streak, and a warning below 30 trades. The daily summary includes the day's trades and AI token use. ([performance.py](paperbot/performance.py)) |
| Can a stale quote cause a bad entry? | Entries are refused on quotes older than `max_quote_age_seconds` (60). |
| What stops a losing streak? | After 3 losing trades in a row, no new entries for the day (with an alert). Entries are spaced at least 5 minutes apart, and each risks at most 0.5% of equity to its stop. |
| Can a poisoned headline steer the AI? | News is stripped of invisible and formatting characters, normalized, capped in length, and labeled untrusted. The prompt says never to follow instructions found in tool output. |
| Does the AI see useful intraday context? | Code computes VWAP, the 15-minute opening range, the first-half-hour return, RSI(14), ATR(14), EMA 9/21 trend and recent relative volume, and puts them in the prompt. |
| Can I get real-time setup alerts? | Every 5 minutes during trading hours the watcher pushes opening-range breaks and strong first-half-hour moves, once per symbol per day. They're information only. |
| Do winners give back gains? | Once a position is up 30%, the broker stop moves to breakeven. It only ever moves up. Optional trailing stop. A replacement stop that fails the risk check now leaves the old stop in place. |
| Can it scalp? | A time stop (`max_hold_minutes`), an end-of-day close (`close_all_at`), and a scalp profile, [config.scalp.yaml](config.scalp.yaml). |
| Does it avoid scheduled events? | Entry blackout windows, starting with the FOMC decision on Wed 2026-10-28, 13:45–15:00 ET. |

### Round 2: more research, more checks

A second pass brought the total to 140 cited sources, and tested exit settings on real option
prices. [docs/RESEARCH.md](docs/RESEARCH.md) has the details (findings 11–28), and
[docs/PARAMETERS.md](docs/PARAMETERS.md) explains every setting and every Alpaca order
parameter.

| Area | What changed |
|---|---|
| Entries | Refused before earnings (MSFT 10-28, AAPL 11-02, NVDA 11-18), outside \|delta\| 0.30–0.70, under 100 open interest, or decaying faster than 10%/day. At most 2 calls (or 2 puts) at once. 10% spread cap. Blackouts for jobs and CPI mornings. |
| Sizing | Assumes a stop-out loses 1.5× the stop distance; the worst simulated stop fills hit ~2×. Past a 1% drawdown, per-trade risk halves. |
| Exits | Positions are closed before an earnings gap. Early-close days shift every cutoff. |
| Safety | Runaway protection: 30 order actions or 5 rejections in 10 minutes trips HALT_ALL. If Alpaca rejects stop orders, code stops take over (with one alert). Refuses to start on accounts below options level 2. Skips stale market data. Slow-tick alerts. Optional dead man's switch (`HEALTHCHECK_URL`). |
| Measuring | Fill alerts with slippage, fill rate, Monte Carlo drawdowns, MAE/MFE, rejection reasons, an edge check (probabilistic Sharpe and the trades needed to be 95% sure), `paperbot replay`. |
| AI input | A compact candidate table (21% fewer tokens) with decay and the max size each limit allows, plus gap, prior-day and implied-move context. |
| Tools | `check-config` (every parameter, what it implies, warnings), `simulate-exits` (exit settings on real historical option bars), `preflight` (pre-open checklist), `eval-prompts` (AI consistency and agreement). |

### Measuring it

```bash
.venv/bin/python -m paperbot report --days 30
```

```bash
.venv/bin/python -m paperbot check-config --broker
```

```bash
.venv/bin/python -m paperbot simulate-exits --days 60 --entry-time 10:30,13:00
```

```bash
.venv/bin/python -m paperbot replay --date 2026-10-26
```

Before the open, run the checklist. It checks the broker, account, clock skew, the AI, the config,
the kill switch, and whether another instance is running:

```bash
.venv/bin/python -m paperbot preflight
```

To check whether the AI's decisions are repeatable, or to compare a prompt or model change
against what it decided before, replay saved prompts. Each replay is a real AI call:

```bash
.venv/bin/python -m paperbot eval-prompts --limit 10 --repeat 2
```

### Switching strategy: profiles

Pick a strategy when you start paperbot, and compare them side by side:

```bash
.venv/bin/python -m paperbot profiles
```

```bash
caffeinate -i .venv/bin/python -m paperbot --profile aggressive run
```

| Profile | File | In short |
|---|---|---|
| `default` | [config.yaml](config.yaml) | 2–14 DTE, AI every 15 min, holds hours to days |
| `scalp` | [config.scalp.yaml](config.scalp.yaml) | 1–3 DTE, AI every 5 min, 45-min time stop, flat by 15:50 |
| `aggressive` | [config.aggressive.yaml](config.aggressive.yaml) | 0–1 DTE SPY/QQQ, AI every 5 min plus an extra cycle on every setup alert, 10 s checks, −15%/+20% exits, breakeven and trailing, 15-min time stop, flat by 15:15, up to 20 entries a day |

The aggressive profile is faster and more frequent, not bigger: per-trade risk (0.5%), the 2% daily
loss limit, the losing-streak breaker and runaway protection stay on. Read its file header first. On
real 0–1 DTE SPY data with no-edge entries, its exits averaged −2.1% per trade, with losses held to
about −17%. It needs the AI to win roughly 43–52% of trades just to break even. On Groq's free tier,
the daily token budget stops its AI cycles early in the afternoon; exits keep running.

Switching applies the new profile's exits to positions you already hold. For example, the
aggressive 15-minute time stop would close an older position at the first check, so switch when
you're flat. Only one profile runs at a time: they share `logs/` and the kill switch.

### The scalp profile

[config.scalp.yaml](config.scalp.yaml) trades only SPY and QQQ, 1–3 days to expiration. It has
a 6% spread cap, a −20% stop, a +30% target, breakeven after +12%, a trailing stop, a 45-minute
time stop, and closes everything at 15:50. Run it with `--config config.scalp.yaml` instead of
the default profile, not alongside it. It consults the AI every 5 minutes, which Groq's free
tier can't sustain (see the file's header). This is "scalping" in minutes, not seconds: an AI in
the loop can't react second by second, and on free indicative quotes nothing can.

## Chart signals on your Robinhood positions

`paperbot scan` reads your positions in a real Robinhood account and pushes buy and sell signals
to your phone. It is **read-only**: [robinhood.py](paperbot/robinhood.py) can call only
`get_accounts`, `get_equity_positions` and `get_equity_historicals`. Any other tool name is
refused in code before a request is sent, and a test checks the list. It never trades,
on Robinhood or on Alpaca, and these are technical signals, not advice.

Setup, once:

1. In claude.ai, open Settings > Connectors > Robinhood and copy the MCP server URL into `.env`
   as `ROBINHOOD_MCP_URL`.
2. Sign in: `.venv/bin/python -m paperbot robinhood-login`. A browser window opens for
   Robinhood's sign-in, then your accounts are listed (masked). The tokens are kept in
   `~/.config/paperbot/robinhood-oauth.json` (mode 600).
3. Put the account to scan in `.env` as `ROBINHOOD_ACCOUNT_NUMBER`.

Then:

```bash
.venv/bin/python -m paperbot scan --no-alerts
```

```bash
caffeinate -i .venv/bin/python -m paperbot scan --live
```

`scan` prints a table (position, last price, P&L, RSI, distance from VWAP, trend) and every new
signal. `--catch-up` checks every bar since the open, not just the last one, and alerts only signals not
already sent today; it's for scans hours apart. A print-only run (`--no-alerts`) never marks a signal as
sent.

To scan every 2 hours without keeping a terminal open, a launchd job
(`~/Library/LaunchAgents/com.paperbot.scan.plist`) runs `paperbot scan --catch-up` on weekdays at
11:32, 13:32, 15:32 and 16:07, in the Mac's time zone (set it to Eastern): 2 minutes after a bar closes,
so it never races the live SPY scan below. If the Mac is asleep, launchd runs the missed scan when it
wakes. Output goes to `logs/scan.log`. To stop it:

```bash
launchctl bootout gui/$(id -u)/com.paperbot.scan
```

A second job (`~/Library/LaunchAgents/com.paperbot.spy-live.plist`) runs `paperbot scan --live` all the
time: it starts at login, restarts if it crashes, and sleeps between the sessions it scans. Its log is
`~/Library/Logs/paperbot/spy-live.log`, outside Downloads, because launchd can't open a log file inside
Downloads that another app created. To watch it, and to stop it:

```bash
tail -f ~/Library/Logs/paperbot/spy-live.log
```

```bash
launchctl bootout gui/$(id -u)/com.paperbot.spy-live
```

`--live` scans a few seconds after each 5-minute bar closes, 4:00–20:00 ET on weekdays, and sends alerts
through your ntfy or Telegram setup. Everything it does comes from the `scan:` block in `config.yaml`:

- `sessions: [pre, regular, post]` is when it runs: pre-market (4:00–9:30), regular hours (9:30–16:00)
  and after hours (16:00–20:00). The last candle of a session is scanned when it closes. Pre-market and
  after-hours candles count for indicators and patterns, and their volume is compared with other
  extended-hours candles. VWAP, the opening range, the high and low of day and the prior day's levels
  always come from regular hours. Robinhood's overnight session (20:00–4:00) isn't scanned.
- `live_symbols: [SPY]` is what it scans (empty: everything you hold plus the watchlist).
- `tick_seconds: 10` also checks the live price every 10 seconds between candle closes (read-only
  `get_equity_quotes` and `get_option_quotes`); `live_positions_seconds: 60` re-reads positions at most
  once a minute in between. When the price crosses VWAP, the high or low of day, the opening range, the
  prior day's high, low or close, or a pivot inside the forming candle, the phone gets a `LIVE` alert at once,
  marked "not confirmed until it closes"; the same cross waits `tick_cooldown_minutes` (10) to alert again.
  Each check also logs a status line with the price and your options' mark and P&L. That line isn't pushed:
  a push every 10 seconds would be 2,340 a day, far past ntfy.sh's limit of 250.

The symbol list changes while the scan runs, with no restart, from the command line or from anything that
calls `paperbot.livelist.LiveList` (an AI tool, a web page):

```bash
.venv/bin/python -m paperbot live-symbols add QQQ NVDA --by ai
```

`live-symbols list`, `remove`, `set` and `reset` (back to `config.yaml`) work the same way, and `--json`
prints the result for a program. The list is kept in `logs/live_symbols.json`, written atomically; the scan
rereads it before every check and scans a new symbol at once. `--only SPY` and `--tick 30` on the command
line override the config for one run. `--symbols SPY,QQQ` adds symbols to a single scan; `scan.watchlist`
adds them to every scan.

Option positions count too: a long call or short put is bullish, a long put or short call bearish, so
an alert on SPY says "You hold 3 SPY 765 puts expiring 10/27 (avg 0.27): this signal goes against it."
Scans running side by side reread the journal after each fetch, so a signal one of them sent isn't sent
again by the other. It doesn't need Alpaca keys or the AI, and it
can run beside `paperbot run`.

The signals ([patterns.py](paperbot/patterns.py)), on completed 5-minute bars only:

| Group | Signals |
|---|---|
| VWAP | reclaim, loss, bounce off it, rejection at it (the low or high within `vwap_touch_atr`, 0.1 ATR, of VWAP) |
| RSI(14) | into oversold (< 30) or overbought (> 70), and back out |
| Trend | EMA 9/21 cross, MACD (12, 26, 9) signal-line cross |
| Bollinger (20, 2) | close back inside a band; a squeeze that breaks out |
| Support / resistance | a test that held, and breakouts and breakdowns with a volume check. Levels: prior-day high, low and close, classic pivots (R1/R2, S1/S2), the 15-minute opening range, and the high and low of day |
| Candles | bullish or bearish engulfing, hammer, shooting star, only at a support or resistance (VWAP included). A hammer not after a rise and a shooting star not after a decline, judged as the candlestick patterns judge it: after a rise that wick is a hanging man, and one candle never gets both names |
| Volume | a bar at 3x or more of the 20-bar average |
| Daily | golden or death cross (50/200-day), new 52-week high or low |
| Classic chart patterns | double top / bottom, triple top / bottom, head and shoulders and inverse (through the neckline); ascending, descending and symmetrical triangles, rising and falling wedges, channels up and down, rectangles (through either trendline); bull and bear flags and pennants (a 3-ATR pole, a pause, a break in the pole's direction). Drawn from swing highs and lows of 1 ATR or more over the last 120 bars; weak on light volume |
| Candlestick patterns | every pattern on thinkorswim's Candlestick tab, bullish and bearish where both exist: abandoned baby, advance block, belt hold, breakaway, concealing baby swallow, dark cloud cover, deliberation, doji, downside / upside gap three methods, downside / upside tasuki gap, engulfing, evening / morning star and doji star, falling / rising three methods, hammer, hanging man, harami, harami cross, high / low price gapping play, homing pigeon, identical three crows, in neck, inverted hammer, kicker, ladder bottom, long-legged doji, marubozu, mat hold, matching low, meeting lines, on neck, piercing line, separating lines, shooting star, side-by-side white lines, stick sandwich, three black crows, three inside / outside up and down, three-line strike, three stars in the south, three white soldiers, thrusting, tri-star, two crows, unique three river bottom, upside gap two crows, Williams fractal, ZigZag step; plus dragonfly and gravestone doji, spinning top and tweezers. Reversals need a move into them (`candle_trend_atr`) |
| VWAP coil | a tight box (at most 2.5 ATRs tall, 8 candles or more) with a flat VWAP running through it, on volume at most 0.75x the day's before it, then a close out of the box and past VWAP: a breakout up or a breakdown. The alert names the shape that led into it (lower highs into a flat floor is a descending triangle, falling lows too a falling wedge), the volume behind the break (under 1.2x the box's is weak), a stop past the box and a measured target (the height from the day's low, or high, added to the break). On SPY on 2026-11-25 it fires once, at the 12:00 candle (703.81): box 697.38-702.02 since 10:40, target 711.62, which SPY passed at 12:50 on its way to 718 |
| Fibonacci | AB=CD, Gartley, Bat, Butterfly, Crab and Three Drives (bullish and bearish), when price turns at D; the first test that held at the 38.2 / 50 / 61.8 / 78.6% retracement of the latest swing of 3 ATRs or more |

`paperbot patterns` lists all of them (118 kinds) with their group and what the scan does with each:
alert, log only or off. `scan.pattern_groups` turns a whole group (classic, candlestick, fibonacci) on or off,
`scan.disabled_patterns` drops single patterns, and `scan.log_only_patterns` keeps them in the log without a
phone alert; by default doji, long-legged doji, spinning tops and Williams fractals, which on 5-minute bars
come every few minutes.

Every alert says whether the signal goes **with or against** your position. A buy signal on a
short or a sell signal on a long is sent at high priority. Noise control: a cross must close
0.2 ATR past the line, MACD and EMA crosses need a real swing first, the opening gap bar reports
only level breaks, each signal family has a 30-minute cooldown on each symbol, and each scan sends
one alert per symbol. On a choppy real NVDA session (2026-10-26) that came to 33 alerts, down
from 61 before the filters. Raise `scan.cooldown_minutes` for fewer.

### The bigger picture: when the 5-minute signal isn't the whole story

A 5-minute signal sees a few candles. Before it's alerted, [context.py](paperbot/context.py) checks it
against the last `scan.context_minutes` (3 hours) of the same chart and against 15-minute candles
(`scan.context_bar_minutes`). Each piece of evidence gets a side and a weight:

| Weight | Evidence |
|---|---|
| 3 | A chart pattern that broke in the window and still holds (price hasn't closed back through its line), on the 5-minute or the 15-minute chart: head and shoulders and inverse, double and triple tops and bottoms, triangles, wedges, channels, rectangles, flags, pennants. A "break" on the opening bar is the overnight gap and doesn't count |
| 2 | A head and shoulders (or inverse) or a triple top or bottom **still forming**: the last shoulder is in place, the neckline hasn't broken, price is within 3 ATRs of it. And the swing structure: lower highs and lower lows, or higher highs and higher lows |
| 1 | A double top or bottom still forming; the 15-minute EMA 9/21 trend and MACD; 15-minute RSI past 70 or 30 (the risk is the other way); price above or below VWAP |

The weights add up to a score; at `scan.context_threshold` (3) or more either way, the picture is bullish or
bearish. A signal **conflicts** when any factor of weight 2 or more points the other way, or the score does.
With `scan.context_mode: warn` the alert's title says "against the bigger picture", it goes out at high
priority, and it ends with the reasons, for example (from a drawn chart in the tests):

> BUY T 13:35 Support test held at 99.60 ... WARNING: Bigger picture (last 3h) is bearish, score -6: head and
> shoulders on the 5-minute chart broke down at 13:00 through 101.20, still below it; lower highs (106.05 then
> 103.15) and lower lows (101.05 then 98.45); price below VWAP 101.64. This buy signal goes against it.

`suppress` logs conflicting signals without pushing them; `off` turns the check off. Every scan prints the
bigger picture per symbol, the journal records `context`, `context_score` and `conflict` on each signal, and
the web page shows them.

Tops and bottoms also warn **before** they break: when price first closes within `scan.forming_near_atr` (0.5)
ATRs of the neckline of a head and shoulders, triple or double top or bottom that's still forming, the scan
alerts "Head and shoulders forming" (or the others), with the neckline that would confirm it. On the real
SPY session of 2026-10-27 the check flagged the two morning sell signals (10:35, 11:20) as going against a
15-minute uptrend; SPY went on to 771.

## Order flow

[orderflow.py](paperbot/orderflow.py) reads the trade tape. It covers absorption and its confirmation (Bookmap), footprint imbalances and exhaustion (Axia Futures), and Fabio Valentini's trend-continuation and failed-breakout models. The signals can go into:
- the AI's prompt
- the bot's setup alerts
- the scanner's charts, with tooltips
- a panel under each dashboard chart: every candle's delta (shares bought at the offer minus shares
  sold at the bid) as green or red bars, and the session's cumulative delta (CVD) as a line
- a check on every chart-pattern signal (breakouts, support tests, head and shoulders, candlesticks
  and the rest): **order flow agrees** when the signal candle's delta and the CVD over the last 3
  candles point the signal's way, **disagrees** when they point against it, **mixed** otherwise.
  It shows as a tag in the signal feed and tooltip, and in the phone alert's title and text
  (`orderflow.check_signals`, `orderflow.check_bars`). LIVE level crosses get the same check from
  the forming candle's delta so far. With `orderflow.check_mode: filter` (this repo's setting), a
  signal or live cross that order flow disagrees with becomes log only: it stays on the page, grey
  on the chart, and isn't pushed to the phone. `tag` only shows the verdict
- the scanner's bigger picture: a CVD clearly rising or falling over the last 3 hours counts as a
  weight-1 factor (`orderflow.in_context`)

It is **off in the code's defaults**; this repo's `config.yaml` turns it on for practice. On Alpaca's free IEX feed, the signals didn't match the market's real order flow: 1 of 20 setups in a week matched the full tape. The live version needs the paid full-market feed (`orderflow.feed: sip`).

To study any past session for free:

```bash
.venv/bin/python -m paperbot orderflow SPY,QQQ --date 2026-11-13 --days 5 --detail
```

[docs/ORDERFLOW.md](docs/ORDERFLOW.md) has the rules, the IEX vs full-tape comparison and a week of results.

## Web page

```bash
.venv/bin/python -m paperbot web --open
```

A local page at http://127.0.0.1:8765/ for everything the command line does:

- **Dashboard**: each live symbol's 5-minute candles with its signals marked (labels on the latest few) and
  its levels drawn (VWAP, high and low of day, opening range, prior-day high, low and close, pivots), the live
  price, RSI, trend and the scanner's bigger-picture reading; your positions with live P&L; today's signals as
  they come, filtered by symbol, side, against your position, and log-only. Add or remove live symbols at the
  top; the running scan follows within one check.
- **Charts**: any symbol or formula, at any interval and in any chart type, with indicators, profiles, footprint,
  bar replay and up to 16 charts at once, plus watchlists (below).
- **Alerts**: price, indicator and multi-condition alerts on a symbol or a whole watchlist (below).
- **Signals**: any day's signals from the journal, searchable, with counts per signal.
- **AI desk**: a separate tab for more AI help, leaving the others as they are. Pick a symbol and a mode (0DTE day
  trade, or swing up to one week) and it shows, from closed candles, whether the 1-week, 1-day, 4-hour and 1-hour
  charts are with or against an up (call) or down (put) trade: each chart's structure, EMAs, smart money, QQE and
  levels, the levels in the way, and your positions against them. **Ask AI for a plan** runs a LangGraph graph: code
  lists candidate plans (entry, stop and target on real levels, reward:risk 1.5 or more), the AI picks one and the
  facts for and against it, code checks every part and sends a failed answer back (three answers at most), and the
  card waits for your **Took it** or **Pass**. Everything shown is the code's own text and prices; nothing places an
  order.
  A **background watch** keeps running with the tab closed: every 5 minutes of regular hours it checks your positions
  against the bigger charts and follows the plans you took, and alerts your phone only when something changes (the
  charts turn against you, a stop is closed through, a target reached). On a guard EXIT or Against you it asks the AI
  for a verdict (intact, at risk, broken) that code checks, at most 15 times a day.
- **Patterns**: every pattern by group (classic, candlestick, Fibonacci), each set to alert, log only or off.
- **Settings**: every scanner setting with its description and its config.yaml value. Changes go to
  `logs/settings.json` over config.yaml, which stays as you wrote it, and a running scan applies them within
  one check. The full configuration is shown read-only below.
- **Paper bot**: the kill switch (halt AI entries, halt everything, resume), the bot's commands (status,
  report, replay, check-config, profiles, preflight, simulate-exits, rehearse, a print-only scan, test alert,
  protection tick, one cycle, flatten; the last four ask first), their output, and the day's journal.

It reads what the scanner and the bot write (`logs/scan_state.json`, the journal, the kill-switch files)
and changes things only through the same files and commands, so the page, the command line and an AI tool
see one state. The live scanner must be running for the dashboard to move (the launchd job above). The page
is for this computer only: it listens on 127.0.0.1, refuses other host names, and every change needs a token
that's printed into the page when the server starts. The chart library comes from unpkg.com.

**Morning report.** At 10:00 AM Central on trading days the page makes a report (`daily_report` in config.yaml: symbols, time)
and shows an alert; the Report tab has it all: the support to hold, the bullish and bearish scenarios with their levels and the
reason for each, what price has done at the support, and the 4-hour chart. It is worked out from 180 days of 4-hour candles
around the clock: swing highs and lows on three timeframes, the last session's high, low and close, the overnight range,
pivots, the 20 and 50 EMA, the 200 SMA, round numbers and trend lines; prices several of these share become one level. While
the report is open the page says whether the support has held and which levels were reached. "Make a new one now" (or
`paperbot outlook`) makes one at once; `paperbot outlook --at 2026-11-25T11:00` makes it as of then. If the page was off at
10:00, the report is made when it starts, until 3:00 PM Central.

It describes scenarios; it doesn't predict one. On 244 past SPY mornings (December 2025 to November 2026) the support held to the
close 58% of the time and bounced 54% of the times it was touched; levels at random distances did 59% and 50%.

**Signal audit.** `paperbot audit --live` (launchd job `com.paperbot.audit`) checks every signal once a minute while the
scanner's sessions run: the scanner's own, its live crosses, and the QQE, S/R, Squeeze and Smart Money labels on the 1-minute
and 5-minute charts. It is a separate, read-only process. For each one:

1. Is it right? Worked out again from freshly downloaded candles cut at the signal's candle, and checked from its textbook
   definition (`claims.py`) without the code that made it. Signals that should have fired and didn't, and labels that
   disappear, are reported too.
2. Does a second source agree? 16 minutes later, on Alpaca's full-market (SIP) candles.
3. What happened next? How far price went its way after 15 and 30 minutes, beside what any candle that day did.

The page's Audit tab and the charts' tooltips show the results, and a wrong signal alerts your phone (at most 10 messages a
day). `paperbot audit` prints today's. Being right is about the calculation; it doesn't mean the signal pays. When the
computer sleeps (the lid closed, say) the scanner stops: on waking it catches up on the candles it missed, for the charts
and the log, and alerts only the latest.

```bash
launchctl kickstart -k gui/$(id -u)/com.paperbot.audit
```

**Charts tab.** The chart features of TradingView's top plan, on Alpaca market data (read-only), worked out in
`charting.py`, `studies.py`, `formula.py` and `chartdata.py`:

- **Intervals**: seconds (1s to 30s), minutes, hours, days, weeks and months, ticks (10T, 100T, 1000T), price ranges
  (R0.25...), or any custom one (7m, 90s, 250T, R0.2). Intraday candles line up from each session's open (4:00, or 9:30
  without extended hours).
- **Sessions**: regular hours, extended (4:00-20:00), or 24 hours: Robinhood's overnight market too (Sunday 8 PM to Friday
  8 PM ET), from its 1- and 5-minute candles through the scanner's sign-in, borrowed read-only. Alerts can run overnight as
  well. From 4:00 to 20:00 the 24-hour chart shows the whole market's candles, the same as the Extended chart, and
  Robinhood's only overnight: its daytime candles can close cents away from the tape (SPY's 13:53 candle on Nov 27
  closed at 727.92 on Robinhood and 728.18 on the tape). On a half day Robinhood's fill in after the 17:00 close. The
  position guard, the line keeper and the AI read use the same candles.
- **Chart types**: candles, hollow candles, bars, line, area, baseline, volume candles (width by volume), Heikin Ashi, Renko,
  line break, Kagi and point & figure, each by its textbook rule. Box sizes default to ATR(14), rounded.
- **Indicators**: 41 of TradingView's built-ins with the same defaults (moving averages, VWAP with bands, Bollinger,
  Keltner and Donchian channels, Parabolic SAR, Supertrend, RSI, MACD, stochastics, CCI, MFI, ADX, OBV and more), up to
  50 on a chart. Any indicator with a source can take an earlier one's line instead of price (an indicator on an
  indicator, such as a 9-period average of RSI); oscillators get their own panes, scrolled together with the price.
- **Overlays**: the dashboard's QQE, S/R breaks, squeeze and smart money labels (on minute charts up to 30m they are
  worked out from regular-hours candles, as on the dashboard, so the same signals land on the same candles even when
  the chart shows extended or overnight hours); each session's volume profile (from
  1-minute candles); a visible-range profile; TPO (market profile letters by half hour, regular hours, with the point of
  control, value area, initial balance and single prints); and a volume footprint (volume sold at the bid and bought at
  the offer at each price, with delta and the busiest price, rows merged to stay readable as you zoom).
- **Candle patterns** (on by default; the **Candle patterns** switch in the toolbar hides or shows them on every chart
  at once, and the Overlays menu does it for one chart): engulfing, harami, hammer, shooting star,
  marubozu, dark cloud cover and the rest of the scanner's candlestick group, on each closed candle of the chart you're
  looking at (a 1-minute chart's on 1-minute candles, a 5-minute chart's on 5-minute ones), found with the scanner's
  rules. Bullish ones go under the candle, bearish ones over it; where there's no room for a name, a small mark. Hover a
  candle to read every pattern on it and what it means. Doji, spinning tops and other patterns the scanner only logs
  are left out, as are any turned off on the Patterns page; Heikin Ashi, Renko and other averaged or boxed charts get
  none. A closed candle's patterns are worked out once and kept, so the chart reloads stay quick.
- **Formula charts** such as `SPY/QQQ` or `(AAPL+MSFT)/2`, worked out on each candle's open, high, low and close.
- **Bar replay**: click a candle and play the chart forward from it, a candle at a time or 0.5 to 5 a second. Each step is
  worked out again as of that moment, so no candle, indicator value or label uses anything that came later.
- **Up to 16 charts** (1, 2, 3, 4, 6, 8, 9, 12 or 16), each with its own symbol, interval, type and indicators; more
  history on request (up to 60 sessions of minute candles, about 57,000 1-minute candles, and 20 years of daily ones);
  CSV export of the candles and every indicator line.
- **Watchlists**: as many as you like, with last price and change; click a symbol to chart it; "Scan these" makes a list
  the live scanner's symbols.

On the free data plan the whole market's candles and trades arrive 15 minutes late, so the newest 16 minutes of minute
candles come from a live feed: Robinhood's candles when it's connected, IEX's (one exchange) when it isn't or Robinhood's
are more than 5 minutes old. On Nov 27 Robinhood's 1-minute closes were within a cent of the tape's on 79% of SPY's
regular-hours minutes (98% of NVDA's), IEX's on 33% (60%), and IEX had almost no candles before or after hours. Their
volume is that feed's share only (drawn fainter, and the chart says from when and which feed). Once 16 minutes old, the
whole market's candles replace them. Second, tick and range charts and the footprint are built from IEX trades for the same
reason, and the footprint signs each trade buy or sell by the tick rule (regular hours). TradingView items that don't
apply here: buying exchange data, priority support, publishing invite-only scripts, ads, separate desktop and phone apps,
and limits on alerts or chart connections.

**Alerts.** On the Alerts tab (or the Alert button on any chart): one to five conditions on price, volume, a number or any
indicator line (crosses above, crosses below, crosses, is above, is below), all or any of them, on 1-minute to daily
candles, for symbols or every symbol on a watchlist. Each fires only once, once per bar, or once per bar close, and never
expires unless you give it an end date. The web page's process checks them every 15 seconds from 4:00 to 20:00 ET on
weekdays; a match shows on the page (and as a desktop alert if you turn those on) and goes to your phone if the alert
says so. Kept in `logs/alerts.json`, with each match in `logs/alerts_log.jsonl`.

**Trend lines, break and retest** (`trendlines.py`). For trading trend-line breaks: draw lines through swing points on
the higher timeframes first, wait for a candle to close through one, then for a later candle to pull back to it and close
still holding; the stop goes just past the opposing line.

- **Drawing tools** on the Charts tab: trend line (two clicks; it carries on to the right), horizontal line and horizontal
  ray, with a magnet that snaps each point to the candle's open, high, low or close. Click a line to select it, drag it or
  its ends, change its colour, or delete it (the button, or the Delete key). Lines are kept per symbol in
  `logs/drawings.json` (`GET/POST /api/drawings`) and show on every time-based interval. A line moves at a steady rate per
  hour of trading (nights, weekends and NYSE holidays don't count), so it's straight and at the same price on every
  interval of its session. Lines drawn on the 24-hour session run on through the night. On a chart of another session
  (the line keeper's 24-hour lines on a Regular-hours chart, say) a line stays solid and straight, and only breaks
  (dashed) over a night that chart leaves out.
- **Break and retest marks** on each line, on the chart's closed candles: "Break" where a candle closes through it, then
  "Retest held" where a later candle's wick comes back to the line (reaching it, or within a tenth of ATR) and closes on the
  broken side, or "Retest failed" where it closes back through. Hover a mark for what that candle did, with the prices.
  A candle that crosses several lines gets one mark on each side, "Break ↓ ×2" (or "+1" for a mark of another kind);
  the hover lists each line. Bar replay shows them as they happened.
- **Alerts on a line** (select it, then Line alert): price crossing it (up, down or either way), or the break and retest,
  judged on closed candles, firing on the candle that confirms it with that candle's own description. An alert follows
  the line if you move it later.
- **Auto trend lines**: lines through 3 or more swing highs or lows (3 candles each side) that no candle's wick goes past,
  within 0.15 ATR, labelled with their touches; resistance lines stop where a close broke them.
- **The AI's read** (`coach.py`, `scan.ai_monitor*` in config.yaml). Every 10 minutes of regular hours, and within
  90 seconds of an EXIT, Against you, With you or Target from the guard, each symbol you hold goes to an AI.
  - **Which AI:** Groq's free tier by default, on the same `GROQ_API_KEY` as the trading bot. It uses `gpt-oss-20b`,
    then `qwen3.8-27b`, each capped at 120,000 tokens a day so the bot's own fallbacks keep their quota; the bot
    leads with `gpt-oss-120b`. A read is about 5,000 tokens. Gemini or OpenRouter (free tiers), or Claude or Grok
    (billed), are one setting away (`ai_monitor_provider`), with that provider's key in `.env`.
  - **What it sees:** the last hour of 1-minute candles, two hours of 5-minute candles, the 10 nearest lines with
    today's break or retest, today's QQE, squeeze, S/R and structure signals, order flow, the scanner's named levels and
    bigger-picture reasons, the last half hour's phone alerts and guard events, and each position with its P&L and the
    guard's verdict.
  - **What it answers:** for each position, whether the chart favors it, goes against it or is mixed. Each point is
    tied to the candle that shows it. It also gives the patterns it sees and the prices that would change the read:
    each one only as a price from the data and what it is there ("1m down line from 13:13"). The card adds where price
    is against it, from the guard's last close; the AI's own words on what crossing it means aren't kept, since one read
    told a short that a break above a level "reinforces bearish bias".
  - **How it's checked:** a point is dropped if it cites a candle the AI wasn't given, gives a close that isn't that
    candle's close, or says "above" or "below" when its own numbers say otherwise. Groq's first live read said "closed
    726.57 below 726.31"; that point was dropped. Patterns between candles that aren't there, prices outside the day's
    range, watch prices the data doesn't show, and positions you don't hold are dropped too. The page shows how many
    were dropped.
  - **Where it shows:** under each position in the positions card, with today's reads. It goes to your phone when a
    position's lean changes (high priority when it turns against you) and in the guard's HOLD check-ins.
  - **Limits:** the AI is told to describe the chart, not to tell you to buy or sell. A new or replaced key in `.env`
    counts within 15 seconds, with no restart. After an error (no credit, a refused key, a rate limit), it waits
    before trying again.
- **1-minute line keeper** (`linekeeper.py`, `scan.line_keeper` in config.yaml): every minute, on your watchlist and the
  symbols you hold, it draws the current falling line from the top of the leg through the latest lower swing high
  (magenta), and the rising line under the swing lows (cyan). It only draws lines no close has gone through yet,
  starting at most 45 minutes before their latest swing point and at least 8 minutes long. Each line is redrawn through
  each new lower high (higher low) until a candle closes through it. Then it stays as it was, with its Break and Retest
  marks for 30 minutes after the break, then goes, and the next line starts from a later swing point. The newest 3 on
  each side are kept, none older than 6 hours. They're saved with your
  lines (ids `auto1m-…`), so they show on the chart, can carry alerts, and the position guard counts them. A keeper
  line you move or delete is left alone, and no other line is started from its first point. The page sends what it
  last loaded with each save, so a copy up to 10 seconds old doesn't undo the keeper's newest lines.
  The same keeper also runs on **5-minute, 1-hour and 4-hour candles of regular hours** (9:30-16:00, as the Regular
  hours chart shows them: 1h at 9:30 … 15:30, 4h at 9:30 and 13:30), as each such candle closes: lengths scale with the
  candle (a leg of at most 45 candles, points at least 8 apart), ids `auto5m-…`, `auto1h-…` and `auto4h-…`, names like
  "1h up line from Nov 20 15:30". Their lines move on the same amount every candle (a candle clock, as TradingView draws
  a line), so on that chart they're solid and straight through nights, holidays and the short 15:30 candle. **Each
  interval's lines show on charts of that interval only** (1m lines on 1m, 5m on 5m, 1h on 1h, 4h on 4h), and so do
  their Break and Retest marks. The position guard counts them all like any line.
- **Risk**: shares or option contracts from your account size, risk % (1% to start), entry and stop; the stop starts just
  past the nearest line on the other side of price. Arithmetic only.
- **Positions**: your Robinhood holdings (from the scanner) on that symbol's chart, at their average cost, and options at
  their strike, with P&L.
- **Position guard** (`guard.py`): every 15 seconds, each Robinhood position against the lines on its symbol, on
  settled 1-minute closes: the whole market's from 4:00 to 20:00, with Robinhood's live candles for the newest 16
  minutes (as on the charts, since the free data plan delays the full tape), and Robinhood's 24-hour market overnight. Calls and long shares
  look at the nearest horizontal or rising line under price (the floor);
  puts and shorts at the nearest horizontal or falling line over it (the ceiling). The guard gives each position a verdict:
  - **HOLD** while the last close is on the trade's side of that line.
  - **EXIT** from the candle that closes through it, and it stays EXIT until a candle closes back over that line.
  - **No floor** when no line is there.

  Its events:
  - **EXIT**, **Against you** and **Target** (the next level ahead) go to your phone straight away.
  - **With you** goes to your phone when a candle breaks a line in the trade's favour (once per 5 minutes).
  - A **HOLD** check-in goes out every quarter hour of regular hours. It gives the line, the distance to it, the next
    level, the P&L, and, on an option's last day, the time to the close (13:00 on half days, from the exchange calendar)
    and where price is against the strike.

  Each event shows on the candle and in a banner over the chart that leads with the verdict. A candle that broke
  three lines at once gets one label, "With you ×3", and "EXIT +2" when other events came with it; the hover lists each
  with its line and price. On charts other than 1 minute the labels say "1m" ("1m EXIT"): the guard judges 1-minute
  closes, so a 5-minute candle can hold a 1-minute EXIT and, minutes later, a 1-minute With you. They show on charts of
  15 minutes or less: on a daily candle a day of them is noise (the card has the verdict on any chart). When a pass can't
  get candles (no connection), the card says "Not checked" with the time, rather than a line status it doesn't have.

### Trend line sim ([tlsim.py](paperbot/tlsim.py))

The two trend line setups from RdY Investments' reel *Understanding Trend Lines in Trading* (Instagram, Oct 25, 2025),
tested on SPY's 1-minute candles with 0DTE options, and replayed like a video on the **Trend line sim** tab.

- **The lines**, drawn by code the way the video draws them. Swing points are candles with a lower low (higher high)
  than the 5 candles on each side, known once those have closed. A line goes through two of them from the last 150
  minutes: rising under the lows, falling over the highs, through wicks or bodies, whichever touches more. The one drawn
  is the one with the most touches that no candle has closed through. A line is a zone, 0.15 ATR each side. Each line
  uses only candles that had closed by then; a test cuts each day at several candles and checks that nothing changes.
- **A, the bounce:** price reaches the line and the Stochastic (%K 5, smoothing 3, %D 3, the video's settings) dips below
  20 and crosses back above it: buy a call. Mirrored at a falling line with 80: buy a put. The stop goes under the line
  and the wick that touched it; the target is 1 or 2 times the risk (both are tested).
- **B, the breakout:** a falling line; a higher low after the lowest low under it; a green candle closes above the line,
  past its zone: buy a call. Mirrored with a lower high and a rising line: buy a put. The stop is where it broke the
  line; the target is 2 times the risk.
- **C, break and retest (the Charts tab's method)**, from Tori Trades' YouTube video "Give Me 33 Minutes and You'll
  Never Place a Dumb Trade Again", on the Charts tab's own code: the 1-minute line keeper's lines, its Break and Retest
  tracker (a close through a line, then a later candle back to it that closes still on the broken side: "Retest held"),
  and the position guard's exit (a 1-minute close through the nearest line on the trade's side, or back through the
  broken line; it trails as lines are drawn). No target: it rides the trend until then, or 15:55.
- **Tori Trades:** the same entry and exit as C, on the Charts tab's Auto trend lines (through 3 or more swing points
  that no wick goes past, the video's own drawing rule), drawn again each time a swing point becomes known, from the
  last 150 minutes.
- **Not in the video, chosen here:**
  - Entries on candles closing 9:45 to 15:30, and everything closed by 15:55 (30 and 5 minutes before a half day's
    close). One trade at a time.
  - One 0DTE contract at the strike nearest the entry, bought at its 1-minute close and sold when SPY reached the stop
    or target: that level's place in SPY's range that minute, put on the option's range. A cent each way covers the
    spread. A trade in a gap of the option data (Alpaca's feed has a few) gets no option price and isn't counted in
    the dollars.
- **The backtest:** `paperbot tl-sim` (or **Trend line backtest** on the Paper bot tab) runs the last 40 trading days and
  writes `logs/tlsim/`. Oct 2 to Nov 27, 2026, 1 contract per trade:

  | Strategy | Trades | Win rate | Options | SPY points |
  |---|---|---|---|---|
  | A, bounce, 1:1 | 150 | 49% | +$190 | +7.58 |
  | A, bounce, 2:1 | 143 | 37% | +$800 | +18.09 |
  | B, breakout, 2:1 | 147 | 35% | −$394 | −3.53 |
  | C, break and retest (Charts tab lines) | 401 | 27% | −$618 | +2.58 |
  | Tori Trades (auto lines) | 245 | 19% | −$959 | −3.21 |

  The same 40 days on **5-minute** and **1-hour** candles (the 1m / 5m / 1h switch on the page; the days before warm
  up the lines and indicators, trades are on the day itself, priced on the option's candles of the same size):

  | Strategy | 5m: trades, win rate, options | 1h: trades, win rate, options |
  |---|---|---|
  | A, bounce, 1:1 | 22, 45%, −$130 | 1, 0%, −$16 |
  | A, bounce, 2:1 | 20, 40%, +$104 | 1, 0%, −$16 |
  | B, breakout, 2:1 | 36, 28%, −$226 | 2, 50%, +$30 |
  | C, break and retest | 64, 36%, +$662 | 0 |
  | Tori Trades | 54, 28%, +$979 | 4, 50%, +$142 |

  On 5-minute candles the break and retest strategies make money where on 1-minute ones they lose: the bigger candles
  filter out the one-minute fake retests. On 1-hour candles a swing point needs 11 hours to confirm, so there are
  almost no trades.

  Forty days is a small sample. A win rate under 50% can still make money when wins are bigger than losses (2:1). C and
  Tori Trades win big when a trend runs (best +$521) but most trades are small losses: the retest often comes a minute
  after the break, the stop sits a few cents away (median 9 cents), and the option's spread and decay take the rest. An
  independent check walked every one of the 1,086 trades through the raw candles and option prices, and none differed.
- **Manual mode** ("Manual: you trade"): the candles play and the chosen strategy's lines draw themselves as before,
  but its trades are hidden and you place your own: **Buy call** (C), **Buy put** (P), **Close** (X), with an optional
  stop and target in SPY prices that sell it when reached. Each is 1 contract, 0DTE at the strike nearest SPY, priced
  on that candle's real option prices like the strategies' trades (today live: bought at the ask, sold at the bid),
  from the day's first candle, closed by 15:55. Your trades, their dollars and your win rate are kept in
  the browser per day and candle size. Switch back to Auto at any time.
- **The player:** pick a strategy, a candle size (1m, 5m, 1h, 4h) and a day (only that day's candles are shown, from
  its 9:30 open; the days before it are used behind the scenes for the lines and the Stochastic), then Play, Pause, step a candle back or forward (← →, Shift for 10), jump to
  the previous or next trade, drag the slider, or change the speed (1× to 30× candles a second). Lines draw themselves
  as they were known at each candle, with their touches. You see BUY call and BUY put arrows, the stop and target boxes,
  and the exits with the option's dollars. The caption says why each thing happened, and the side panel has the
  day's trades and every event; click one to jump there.
- **Live:** "Today, live" runs the same rules on today's candles as they close. Every minute from 9:31 the web service
  takes paper trades, priced on the option's quote at that moment: bought at the ask, sold at the bid
  (`logs/tlsim/live-<date>.json`). Nothing is ordered anywhere.

Nothing here places an order: paperbot only paper trades on Alpaca, and never trades on Robinhood.

A launchd job (`~/Library/LaunchAgents/com.paperbot.web.plist`) keeps the page up: it starts at login and
restarts if it stops, so http://127.0.0.1:8765/ is always there. Its log is
`~/Library/Logs/paperbot/web.log`. After changing the server's code, restart it; to stop it:

```bash
launchctl kickstart -k gui/$(id -u)/com.paperbot.web
```

```bash
launchctl bootout gui/$(id -u)/com.paperbot.web
```

### Lower-wick scalp ([wicksim.py](paperbot/wicksim.py))

Research only; it places no orders. The idea: when a 1-minute candle makes a long lower wick at a 20-minute low, buy just
above the low and sell a little higher inside the same candle. `python -m paperbot.wicksim --days 60` replays SPY's real
trades second by second and buys one at-the-money 0DTE call at real option trade prices, with targets of 1 to 50 cents.

Over 60 sessions to Dec 14, 2026 (2,241 signals, before fees) 39 of the 40 versions tried lost, and the other is small
enough to be luck (+$0.13 a contract, with best-case fills). The low is only known once price has left it: when buying
just above it, it held to the candle's end 38% of the time. Past option quotes aren't available, so fills are estimates.

## Choosing the AI

Set `llm.provider` in `config.yaml` and put that provider's key in `.env`. Everything else (the
risk gate, order funnel, stops, exits, kill switch and alerts) is the same for all three.

| `llm.provider` | Key in `.env` | Default model | JSON answer | Notes |
|---|---|---|---|---|
| `anthropic` | `ANTHROPIC_API_KEY` | `claude-opus-5-5` | Enforced by the API alongside tools | Server-side refusal fallback is on (`fallbacks: "default"`): a falsely flagged request retries on another model |
| `xai` | `XAI_API_KEY` | `grok-4.7` | Enforced by the API alongside tools (Grok 4 models) | Paid; new accounts may get promotional credits |
| `groq` | `GROQ_API_KEY` | `openai/gpt-oss-120b` | Asked for in the prompt. If the answer doesn't validate, one extra tools-free call converts it to the schema | Free tier |

Groq can't combine structured outputs with tools, which is why its answers get the reformat
step. The reformat call is told to keep exactly the proposals the answer states, and its
output still goes through the risk gate like any other proposal.

**Groq's free tier** has a per-minute token limit (around 8,000; whether the requested
`max_tokens` counts toward it isn't documented clearly, so the config keeps it small) and a daily limit (about 200,000 tokens for this model by one account;
check yours at console.groq.com/settings/limits). The `groq` block in `config.yaml` is sized for
it: 6 candidates per underlying instead of 12, 2 tool calls instead of 6, and `max_tokens: 2000`.
A real full-size call measured 4,391 prompt tokens. At a 15-minute interval that's about 24
cycles and roughly 110–160K tokens a day. The daily summary shows the actual count. A call that
hits a rate limit is retried briefly by the SDK; if it still fails, that cycle holds (no trade)
and you get an alert.

**Fallbacks.** `llm.fallbacks` lists models to switch to, in order, when one runs out. A model runs out when:
- today's tokens on it reach its `daily_token_budget`, or
- the provider rate-limits it. A daily quota rests it until midnight; a per-minute limit rests it 2 minutes.

How a switch works:
- If the first AI call of a cycle is rate limited, the next model answers that call at once.
- Later in a cycle the bot holds instead, because the conversation already holds one model's replies.
- You get one "AI fallback" alert per model per day.

Groq counts each model's free quota separately, so every profile falls back to `openai/gpt-oss-20b`, then `qwen/qwen3.8-27b`, on the same key. That is about three times the free daily tokens. All three passed a full rehearsal cycle on the real prompt.

Two providers outside Groq are ready to uncomment in the config once their key is in `.env` (a fallback without its key is skipped):
- `gemini`: the Flash models are free with a Google AI Studio key. On the free tier, Google may use the prompts to improve its products.
- `openrouter`: `:free` models are capped at 50 requests a day.

xAI's Grok API no longer has a free tier.

## Logs

`logs/YYYY-MM-DD.jsonl` has one JSON object per event: the prompt, every AI turn (with token
usage), every tool call, the decision, and every order, rejection, cancel and alert. That's
enough to replay any decision.

```bash
jq -c 'select(.event=="order_rejected") | {symbol, why}' logs/2026-10-26.jsonl
```

## Running it unattended

Run `paperbot run` under something that restarts it if it dies, such as launchd on macOS or
systemd on Linux. You can also use `tmux` while you're trying it out. If the process dies, the
GTC stop orders at Alpaca still protect open positions. Take-profit, the expiry close and the
loss limit don't run until it's back.

On macOS, one script sets up all three as launchd jobs: the web page, the live scanner and the paper
bot. They start at login, keep running when no terminal is open, and come back if they stop. It needs no
admin rights, and it replaces any older copies of the same jobs:

```bash
deploy/launchd/install.sh aggressive
```

| Job | Runs | Restarts | Log in `~/Library/Logs/paperbot/` |
|---|---|---|---|
| `com.paperbot.web` | `paperbot web` | always | `web.log` |
| `com.paperbot.spy-live` | `caffeinate -i paperbot scan --live` | after a failure | `spy-live.log` |
| `com.paperbot.bot` | `caffeinate -i paperbot --profile aggressive run` | after a failure | `bot.log` |

Pass `default` or `scalp` instead of `aggressive` to change the bot's profile. Stop the terminal copies
first: a second bot can't take the lock and keeps retrying every minute. After changing the code, restart a
job; to remove all three:

```bash
launchctl kickstart -k gui/$(id -u)/com.paperbot.bot
```

```bash
deploy/launchd/install.sh --uninstall
```

## What isn't verified yet

- **No order has been placed in market hours yet.** The tests drive the full graph with a fake
  broker and scripted AI replies, and a randomized test checks the risk gate against every limit.
  Against the real services, all of this ran read-only: Alpaca account, positions, quotes,
  greeks, open interest, calendar and historical bars; a full `paperbot rehearse` cycle with
  Groq; and Groq's tool-call round trip. The first real orders will be Monday's.
- **Paper fills are not live fills.** Alpaca's paper engine fills buys at the ask and sells at
  the bid, and free accounts get indicative option quotes. `paperbot report` shows the fill rate
  and slippage you actually get.
- **Stops can fill past their price.** Sizing pads the stop by 1.5×, but a gap can still lose
  more than that; the worst simulated fills reached about 2× the stop.
- **The exit settings were checked on no-edge entries.** `simulate-exits` shows how exits
  interact with decay and costs, not whether the AI's picks make money. Only live paper results
  over 30+ trades can show that, and `paperbot report` includes an edge check for it.
- **Cost.** About 22 AI cycles a day at the 15-minute default, each with up to 3 Groq calls.
  `groq.daily_token_budget` stops AI cycles for the day before the free tier runs out. Token use
  per turn is in the journal and in the daily summary.
