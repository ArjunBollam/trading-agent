# paperbot: instructions for Claude

Start every question about this project from the knowledge base in [docs/kb/](docs/kb/README.md), not the code:

1. Read `docs/kb/README.md` (index, quick facts, "where to change what").
2. Open only the topic file the question needs (01 overview, 02 bot, 03 scanner, 04 web, 05 Charts tab, 06 Trend line
   sim, 07 files and config, 08 history, 09 conventions).
3. Answer from it. Read code only to change it, or when the KB doesn't cover the question or may be out of date (it
   records the commit it was last updated at). When code and KB disagree, the code is right: fix the KB.

When a change alters behavior, a rule, a file, a route or a default, update the matching KB file, add a line to
`docs/kb/08-history.md`, and update the README in the same commit.

Never: place, preview or cancel an order on Robinhood (read-only); trade live (Alpaca paper only); handle the owner's
keys or passwords; commit `.env`, `logs/` or secrets; commit or push unless asked. Every chart label must be literally
true of its candle. Times: the app runs on ET, the owner is in US Central. Details in `docs/kb/09-conventions-and-decisions.md`.

Run tests with `.venv/bin/python -m pytest -q`; restart a service with
`launchctl kickstart -k gui/$(id -u)/com.paperbot.web` (or `.spy-live`, `.audit`, `.bot`).
