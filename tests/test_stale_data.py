"""Old data shown as if it were now (2026-12-13): a Nov 30 AVGO read popping up on the Charts tab, Friday's expired SPY
call still "HOLD, expires today" on Sunday, Friday's "today's allowance is used up" still shown."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from starlette.testclient import TestClient

from paperbot.coach import validate
from paperbot.guard import Guard

TZ = ZoneInfo("America/New_York")


def test_one_lean_per_position_even_when_the_ai_repeats_it():
    answer = {"positions": [{"position": "short 100 AVGO", "lean": "against", "headline": "a", "points": []},
                            {"position": "short 100 AVGO", "lean": "mixed", "headline": "b", "points": []}]}
    clean, dropped = validate(answer, ["short 100 AVGO"], set(), (300.0, 340.0))
    assert [(p["position"], p["lean"]) for p in clean["positions"]] == [("short 100 AVGO", "against")] and dropped == 1


def test_the_guard_forgets_positions_once_nothing_is_held(tmp_path):
    g = Guard(tmp_path)
    g.path.write_text(json.dumps({"updated": "2026-12-11T13:57:20-05:00", "events": [{"kind": "hold"}],
                                  "positions": [{"symbol": "SPY", "position": "750x SPY 710 call 12-11"}]}))
    now = datetime(2026, 12, 13, 19, 0, tzinfo=TZ)
    assert g.clear(now)
    saved = g.load()
    assert saved["positions"] == [] and saved["events"] == [{"kind": "hold"}] and saved["updated"] == now.isoformat()
    assert not g.clear(now)  # nothing left to clear


def make(tmp_path):
    from paperbot.web import server

    base = yaml.safe_load(Path("config.yaml").read_text())
    base["log_dir"] = str(tmp_path / "logs")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(base))
    (tmp_path / "logs").mkdir()
    return TestClient(server.create_app(path, token="t0k"), base_url="http://127.0.0.1"), tmp_path / "logs"


def test_the_page_gets_ai_reads_only_for_symbols_held_and_no_expired_hold_off(tmp_path):
    web, logs = make(tmp_path)
    past = (datetime.now(TZ) - timedelta(days=2)).isoformat()
    (logs / "coach.json").write_text(json.dumps({
        "symbols": {"SPY": {"at": past, "positions": []}, "AVGO": {"at": past, "positions": [{"position": "short 100 AVGO"}]}},
        "status": "Today's free Groq allowance for the chart reads is used up", "retry_at": past}))
    (logs / "guard.json").write_text(json.dumps({"updated": past, "positions": [{"symbol": "SPY", "position": "1x SPY call"}]}))
    r = web.get("/api/coach").json()
    assert list(r["symbols"]) == ["SPY"] and r["status"] is None
    future = (datetime.now(TZ) + timedelta(minutes=5)).isoformat()
    (logs / "coach.json").write_text(json.dumps({"symbols": {}, "status": "Groq is busy", "retry_at": future}))
    assert web.get("/api/coach").json()["status"] == "Groq is busy"  # still waiting: still said
