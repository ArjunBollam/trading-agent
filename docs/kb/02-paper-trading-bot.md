# 2. The paper-trading bot (Alpaca, options)

Runs as `paperbot run` (launchd `com.paperbot.bot`, currently `--profile aggressive`). Trades only Alpaca's paper
account, short-dated options on the `risk.universe` (SPY, QQQ, AAPL, MSFT, NVDA by default; the aggressive profile
SPY/QQQ). Design follows "Autobelay" with its gaps fixed (README "Autobelay's gaps").

## Two loops in one process (`runner.py`)

| Loop | Every | AI? | Job |
|---|---|---|---|
| Watcher (`watcher.py`, `protect.py`) | `schedule.watch_interval_seconds` (30 s; 10 s aggressive) | No | Daily loss limit, losing streak, stale orders, code exits, broker stops, setup alerts, phone commands |
| Decision cycle (`graph.py`) | `schedule.decision_interval_minutes` (15; 5 aggressive) | Once | Ask the AI for proposals, send them through the risk gate |

The cycle runs in a worker thread so the watcher keeps protecting positions while the AI thinks; one lock serializes
order placement. One instance at a time (lock file `logs/paperbot.lock`).

## The decision cycle (`graph.py`)

`preflight → protect → snapshot → research ⇄ tools → decide → execute → report`; any step can end early to `report`.

1. **preflight**: kill-switch files, market open, inside `trading_start`-`trading_end` (09:45-15:45 ET), account matches.
2. **protect**: the watcher's protection pass. Loss limit hit: sell everything, halt for the day. A code exit fired:
   end the cycle (the snapshot would be stale).
3. **snapshot**: account, positions, orders, prices, `features.py` (VWAP, 15-min opening range, first-half-hour return,
   RSI 14, ATR 14, EMA 9/21 trend, relative volume), 12 near-the-money contracts per underlying (6 on Groq), remaining
   loss budget, why each position was opened. No AI call if nothing can be entered and nothing is held.
4. **research ⇄ tools**: five read-only tools (bars, stock snapshot, option chain, option quotes, news); up to 6 calls (2
   on Groq), then `tool_choice: none` forces an answer. News is sanitized and labeled untrusted.
5. **decide**: Pydantic validation against the schema. Refusal, truncation or invalid JSON = **hold**.
6. **execute**: re-check the kill switch, then each proposal goes to the order funnel.
7. **report**: journal + phone alerts.

## The order funnel (`orders.py`) and the risk gate (`risk.py`)

- Fresh broker state and a fresh quote right before each order; snapshot prices are never used.
- `RiskGate.check()` rejects (never resizes): universe, options only, qty cap, DTE window, entry cutoff, blackout
  windows, quote age ≤ 60 s, spread cap (10%), limit ≤ ask, one working entry per contract, max positions (3), max
  same-direction (2), max $ per position (2000), entries per day (6), 5-min cooldown between entries, no entries after 3
  losses in a row, 30-min re-entry cooldown per underlying, risk to stop ≤ 0.5% of equity, remaining daily loss budget,
  buying power, |delta| 0.30-0.70, open interest ≥ 100, decay ≤ 10%/day, earnings blocks. Sells only sell what's held.
- Entries: limit at mid + 20% of the half-spread (`orders.entry_offset`), never above the ask, cancelled after 5 min.
  Exits: limit at the bid, then market after 60 s. Every sell is `sell_to_close` (can't open a short).
- Client order IDs are deterministic per cycle slot (`pb-entry-<slot>-<hash>`), so a retry can't double-fill.
- `flatten_all()` is the one path that skips the gate (it only closes).
- Runaway protection: 30 order actions or 5 rejections in 10 minutes trips `HALT_ALL`.

## Exits (code, never the AI)

`exits:` block: stop-loss % (35 default), take-profit % (60), close at 1 DTE, a real **GTC stop order at Alpaca** for
every position (re-sized each tick, only moved up), breakeven stop after +30%, optional trailing stop, optional time stop
(`max_hold_minutes`) and end-of-day close (`close_all_at`). Positions are closed before an earnings gap; early-close days
shift every cutoff. Sizing assumes a stop-out loses 1.5× the stop distance; past a 1% drawdown per-trade risk halves.

## Kill switch (files in `logs/`, read every tick)

| File | Effect | Set by |
|---|---|---|
| `HALT` | AI stops opening trades; exits keep running | `paperbot halt`, phone `halt`, Paper bot tab |
| `HALT_ALL` | Everything stops, exits too | `paperbot halt --all`, runaway protection |
| `HALT_<date>` | Like HALT for the rest of that day | daily loss limit, `paperbot flatten`, phone `flatten` |

`paperbot resume` clears `HALT` and `HALT_ALL` (not a daily halt). Phone commands (Telegram since 2026-12-14, from the owner's chat ID only; before that ntfy `NTFY_CONTROL_TOPIC`): `halt`, `flatten`, `status`. They can only make things safer.

## Profiles

| Profile | File | In short |
|---|---|---|
| `default` | `config.yaml` | 2-14 DTE, AI every 15 min, holds hours to days |
| `scalp` | `config.scalp.yaml` | SPY/QQQ 1-3 DTE, AI every 5 min, −20%/+30%, breakeven +12%, trailing, 45-min time stop, flat 15:50 |
| `aggressive` | `config.aggressive.yaml` | 0-1 DTE SPY/QQQ, AI every 5 min + a cycle on each setup alert, 10 s checks, −15%/+20%, breakeven and trailing, 15-min time stop, flat 15:15, ≤ 20 entries/day; same 0.5% risk and 2% daily loss limit |

Only one profile runs at a time (they share `logs/` and the kill switch). Switching applies the new exits to positions
already held, so switch when flat. `paperbot profiles` compares them.

## AI providers (`llm.py`, `llm:` block)

| `llm.provider` | Key | Default model | Notes |
|---|---|---|---|
| `groq` (current) | `GROQ_API_KEY` | `openai/gpt-oss-120b` | Free tier. JSON asked in the prompt; one tools-free reformat call if it doesn't validate. Smaller sizes (6 candidates, 2 tool calls, `max_tokens: 2000`) |
| `anthropic` | `ANTHROPIC_API_KEY` | `claude-opus-5-5` | Structured output with tools; server-side refusal fallback |
| `xai` | `XAI_API_KEY` | `grok-4.7` | Paid |

Fallbacks (`llm.fallbacks`): when a model hits its `daily_token_budget` or a rate limit (daily quota rests it until
midnight, per-minute 2 minutes), the next one answers: `openai/gpt-oss-20b`, then `qwen/qwen3.8-27b` on the same Groq key
(each model has its own free quota). Gemini and OpenRouter are ready to uncomment. One "AI fallback" alert per model per
day. Groq's free tier is ~8,000 tokens/min and ~200,000/day per model; a full call is ~4,400 prompt tokens.

## Commands (`paperbot <command>`; also buttons on the Paper bot tab)

`run`, `cycle`, `watch-once`, `flatten`, `halt [--all]`, `resume`, `status`, `report [--days N]` (round trips, win rate,
expectancy, profit factor, Monte Carlo, edge check), `test-alert`, `profiles`, `simulate-exits` (exit settings on real
historical option bars, no-edge entries), `preflight` (pre-open checklist), `rehearse` (full cycle on real data and AI,
never trades), `eval-prompts` (replay saved prompts; costs tokens), `replay --date` (a day's timeline from the journal),
`check-config [--broker]`.

## What isn't verified (README "What isn't verified yet")

Paper fills aren't live fills (Alpaca fills buys at the ask, sells at the bid; free accounts get indicative option
quotes). Stops can fill past their price (worst simulated ~2× the stop). Exit settings were checked on no-edge entries;
only 30+ live paper trades can show an edge (`paperbot report` has an edge check).
