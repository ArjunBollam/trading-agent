# 7. Data files, config and services

## `logs/` (gitignored; all on this Mac)

| File | Written by | Read by | Holds |
|---|---|---|---|
| `<YYYY-MM-DD>.jsonl` | bot, scanner (journal.py) | web (Signals, Paper bot), replay, report | One JSON event per line: prompts, AI turns with tokens, tool calls, decisions, orders, fills, rejections, alerts, scanner `signal`s |
| `HALT`, `HALT_ALL`, `HALT_<date>` | CLI, phone, web, protect.py | bot every tick | Kill switch |
| `paperbot.lock` | bot | bot | One instance at a time |
| `scan_state.json` | scanner | web (Dashboard, guard, coach, line keeper) | Each live symbol's candles, levels, signals, overlays, holdings and options, session |
| `scan_chart_1m.json` | scanner | web `/api/chart` | 1-minute candles and order flow for the dashboard's 1m switch |
| `live_symbols.json` | CLI / web / AI tool | scanner each check | The live scan's symbols |
| `settings.json` | web Settings / Patterns | scanner, web | Runtime overrides over config.yaml `scan:` (`overrides.py`) |
| `drawings.json` | web (`/api/drawings`), line keeper | charts, guard, alerts, coach | Lines per symbol |
| `linekeeper.json` | line keeper | line keeper | Which auto lines it drew, which the owner moved/deleted, used first points |
| `guard.json`, `guard_log.jsonl` | guard | web `/api/guard`, coach | Position statuses, verdicts, last 60 events, seen keys, broken EXITs, check-in slots / every event |
| `coach.json`, `coach_log.jsonl` | AI read | web `/api/coach`, guard check-ins | Latest read per symbol, spend, status / every read |
| `alerts.json`, `alerts_log.jsonl` | web Alerts tab / alert checks | web | Alerts / each match |
| `watchlists.json` | web | web | Named watchlists |
| `audit/<date>.json`, `audit_state.json` | audit | web Audit tab | Each signal's verdict, second source, follow-through |
| `reports/` | outlook | web Report tab | Morning reports |
| `tlsim/` | `tl-sim`, live step | web Trend line sim | `summary.json`, `days/`, `cache/`, `live-<date>.json` |
| `wicksim/` | `python -m paperbot.wicksim` | it | Lower-wick scalp backtest: cached SPY and option trades, results |
| `rehearsal/` | `paperbot rehearse` | — | Dry-run journals |
| `simcache/` | `simulate-exits` | it | Cached option bars |
| `optionflow/` | web (Charts tab, Options volume switch) | Charts tab | `<SYMBOL>_<date>.json` per finished day: option volume per minute (calls, puts) and its big sweeps; never fetched again |
| `insiders/` | web (Insider sells tab) | Insider sells tab | `<day>.json` per filing day: every Form 4 read (its sale and purchase lines, counts of other codes), daily low/high per symbol and day, `complete` once read after EDGAR closed |
| `psychology/` | web (twice a day) | web Market psychology | `latest.json` (newest read), `history.jsonl` (one line a read), `status.json` (progress or error), `pastes.json` (pasted text, 4 MB at most) |
| `desk/` | web (AI desk tab) | web AI desk | `runs.jsonl` (every plan run: symbol, mode, the AI's answers, the failed checks, the card), `decisions.jsonl` (your Took it / Pass, with the price then and its drift). `plans.json` (plans you took, followed by the watch), `watch.json` (the watch's switches and last status per position, its AI count), `watch_log.jsonl` (every alert it sent). `test-runs-2026-12-13/`: the runs made while building it |

## `trader/` (gitignored): the day-trader-skill tools' files

`config.json` (the limits: Day trader tab, Your limits), and what each tool hands the next: `watchlist.json` (scanner),
`entry.json`, `plan.json` (exit), `timemachine.json`, `orders.json` (budget: proposals only, never sent), `alerts.json`,
`prices.json`, `universe.txt`, `state/` (news, risk verdicts, alerts, pelosi). The Day trader tab can only read and
write inside this folder.

Outside the repo: `~/.config/paperbot/robinhood-oauth.json` (Robinhood tokens, mode 600);
`~/Library/Logs/paperbot/{web,spy-live,bot,audit}.log` (service logs); `~/Library/LaunchAgents/com.paperbot.*.plist`.

## Config files

`config.yaml` (default profile), `config.scalp.yaml`, `config.aggressive.yaml` (the bot runs this one). Validated by
`config.py` (Pydantic), which refuses values that disable a limit. `docs/PARAMETERS.md` explains every setting.
Top-level blocks:

- `options_feed: indicative`, `stock_feed: iex` (Alpaca free plan), `log_dir: logs`, `account_number`.
- `schedule:` timezone America/New_York, `decision_interval_minutes` 15, `watch_interval_seconds` 30, `trading_start`
  09:45, `trading_end` 15:45, `no_new_entries_after` 15:15.
- `risk:` universe, caps (contracts 5, $2000/position, 3 positions, 2 same direction, 6 entries/day), daily loss 2%
  (soft 1%), DTE 2-14, spread 10%, min hold 20 min, re-entry cooldown 30, risk/trade 0.5%, 3 losses in a row, entry
  cooldown 5, quote age 60 s, blackouts, delta 0.30-0.70, OI ≥ 100, stop slippage 1.5×, theta ≤ 10%/day, earnings dates,
  runaway limits (30 actions / 5 errors per 10 min).
- `exits:` stop 35%, target 60%, close at 1 DTE, broker stop on, exit TTL 60 s, breakeven at +30%, trailing off, time
  stop off, close-all off.
- `orders:` entry offset 0.2 of the half-spread, entry TTL 5 min.
- `llm:` provider groq, tool calls, candidates, proposals, per-provider blocks, `fallbacks`.
- `alerts:` telegram (since 2026-12-14, in config.yaml, config.aggressive.yaml and config.scalp.yaml: ntfy.sh's free
  tier stopped at ~250 messages a day), dedupe 600 s. `.env`: `TELEGRAM_BOT_TOKEN` (from @BotFather) and
  `TELEGRAM_CHAT_ID` (the owner's private chat with the bot; `load_dotenv` skips empty lines, so a filled line later in
  the file wins). The bot service runs `--profile aggressive`, so it reads config.aggressive.yaml, not config.yaml.
  Telegram takes about 1 message a second in one chat: on 429 `TelegramChannel.send` waits `retry_after` (up to 5 s,
  twice), else logs `alert_failed`. Messages are cut at 4,096 characters.
- `orderflow:` enabled, feed iex, check_mode filter, etc.
- `scan:` everything the scanner and the web's background features use: watchlist, bar_minutes 5, cooldown 30, RSI
  30/70, min_cross_atr 0.2, vwap_touch_atr 0.1, live_symbols [SPY], tick_seconds 10, sessions, pattern groups, log-only
  patterns, candle_trend_atr 0.75, pattern geometry, coil settings, context settings, `qqe`/`sr_breaks`/`squeeze` on,
  `line_keeper`, `ai_monitor*` (provider groq, model, fallbacks, daily tokens, minutes 10, effort).
- `daily_report:` symbols and time (10:00 America/Chicago).
- `psychology:` (not in config.yaml; defaults in `config.py` `PsychologyConfig`) enabled, `at` 08:00 and 20:00, timezone
  America/Chicago, model claude-opus-5-5, effort medium, StockTwits symbols SPY/QQQ and 5 pages, Reddit 8 hot posts a
  subreddit (16 for WSB) and 900 calls a read, pastes count 36 h.
- `strategy:` the plain-language strategy the AI is given.

## `.env` (names only; values are secret, never commit)

`ALPACA_API_KEY`, `ALPACA_SECRET_KEY` (paper), `ANTHROPIC_API_KEY`, `XAI_API_KEY`, `GROQ_API_KEY`, `NTFY_TOPIC`,
`NTFY_CONTROL_TOPIC`, `NTFY_TOKEN`, `HEALTHCHECK_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `ROBINHOOD_MCP_URL`,
`ROBINHOOD_ACCOUNT_NUMBER`, and for Market psychology `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USERNAME`,
`MUSE_EMAIL`, `MUSE_EMAIL_APP_PASSWORD`, `MUSE_IMAP_HOST` (default imap.gmail.com), `MUSE_FROM` (all optional; read
fresh from `.env` at each read), and for Insider sells `SEC_USER_AGENT` (optional; read when the web app starts). A changed key in `.env` is picked up by the AI read within 15 s without a restart.

## Services (launchd)

| Job | Restart command |
|---|---|
| `com.paperbot.web` | `launchctl kickstart -k gui/$(id -u)/com.paperbot.web` |
| `com.paperbot.spy-live` | `launchctl kickstart -k gui/$(id -u)/com.paperbot.spy-live` |
| `com.paperbot.audit` | `launchctl kickstart -k gui/$(id -u)/com.paperbot.audit` |
| `com.paperbot.bot` | `launchctl kickstart -k gui/$(id -u)/com.paperbot.bot` |

If a job isn't loaded (after a reboot): `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.paperbot.X.plist`.
`deploy/launchd/install.sh <profile>` installs web, spy-live and bot (and replaces older copies); `--uninstall` removes
them. Which code a change needs restarted: scanner signal code → spy-live (and audit); web server, guard, line keeper,
coach, chart data, tlsim live → web; bot code → bot. Static files → just reload the page.
