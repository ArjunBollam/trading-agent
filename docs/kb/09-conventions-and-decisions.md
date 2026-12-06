# 9. Conventions and decisions

How to work on this project, and the owner's standing preferences. These come from the owner's own requests.

## Safety (never)

- Never place, preview or cancel an order on Robinhood, from any code or tool. Robinhood is read-only.
- Never switch the bot to live trading or live keys. Paper only.
- Never install a skill or plugin that can place orders (day-trader-skill's `trader-broker` was left out for this); read every script of a new skill before installing it.
- Never type or handle API keys, passwords or payment details for the owner; they put keys in `.env` themselves.
- Never commit `.env`, `env`, `logs/`, tokens or account numbers. Scan staged diffs for secrets before committing.

## Accuracy (the owner trades real money off these screens)

- Every label, signal and line must be literally true of the candle it sits on, on the candles the chart shows. A level
  "tested" must have been reached; otherwise say "came within 0.12 of". Say which timeframe a label is from.
- New indicators and signals get an independent check in `claims.py` (signal audit) or, for simulators, an independent
  re-derivation from raw data before results are reported.
- One label per candle and side for a kind of mark; never the same label twice on one candle; never two contradictory
  names on one candle. Group as "×N" / "+N"; the hover lists everything.
- Clutter gets an easy on/off switch in the toolbar, not only a menu item.
- Never show an AI's own wording about what a price move means; show facts the code computes.
- Before saying something works, verify it: run the tests, restart the service that runs the code, and check it in the
  browser (the built-in browser pane at http://127.0.0.1:8765/). Report numbers honestly, including losses and limits.
- Look for the same kind of bug elsewhere when one is found (e.g. after the "With you ×3" report, every label source was
  audited across 1m/5m/15m/1D and several symbols).

## Time zones

The code and the page run on New York time (ET). The owner is in US Central (one hour earlier) and gives times in CST;
when scheduling or reporting, say both. The morning report runs at 10:00 America/Chicago.

## Git and releases

- Commit or push only when the owner asks ("push to main"). Then: create a branch (`git switch -c <name>`; the working
  tree carries over), commit only the files of that change, push the branch, fast-forward main
  (`git fetch . <branch>:main`), switch to main, push main. End commit messages with the Co-Authored-By line.
- Update the README (feature docs and the test count in Highlights) and this knowledge base in the same commit.
- The repo is **public**: screenshots and docs must not show holdings, share counts, P&L, account numbers, alerts or the
  AI's read on positions. README screenshots are made with headless Chrome with the positions card hidden and the
  Positions overlay off.

## Explaining things to the owner

The owner is learning options and trading terms. Explain plainly with concrete numbers, define every term (call/put basics
are known; spreads, Greeks, GEX and similar need defining), and keep answers concrete rather than abstract.

## This Mac's quirks (check these before blaming paperbot)

- launchd agents (web, spy-live, bot, audit) don't always load after a reboot: `launchctl kickstart gui/$(id -u)/com.paperbot.X`
  or `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.paperbot.X.plist`.
- Closing the lid on battery sleeps the Mac despite `caffeinate`; the scanner and bot stop (signals missed, e.g. Nov 25
  12:54-13:18 ET).
- Python is `~/.local/python3.13` (python-build-standalone); the system `python3` is 3.7; use `.venv/bin/python`.
- The built-in browser is signed in to TradingView, which allows one live chart: opening a TradingView chart there cuts
  off the owner's own.
- `node` is at `/usr/local/bin/node` (used for `node --check` on the page scripts). No ruff in the venv.

## Open caveats

- No bot order has been placed in market hours yet (as of the README); paper fills aren't live fills.
- The Trend line sim's live mode and the newest-minute Robinhood feed hadn't run in a live session yet when written
  (first one: Monday 2026-11-30).
- Order flow on the free IEX feed doesn't match the real tape; the full tape needs a paid plan.
- Alpaca's free option data has gaps; a trade in a gap has no option price.
- The README's "Decision cycle 15 min" is the default profile; the running bot uses the aggressive profile (5 min).
