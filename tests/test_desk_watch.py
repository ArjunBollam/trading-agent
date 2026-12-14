"""The AI desk's background watch (paperbot/desk_watch.py) and its AI check (paperbot/agents/watch_graph.py): alerts only
on changes, plans followed to their stop, target or time limit, the AI asked only on guard events within its limits, and
every AI verdict checked by code. No network."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from test_desk import GOOD, Script, snap

from paperbot import desk_watch as dw
from paperbot.agents import watch_graph
from paperbot.agents.runner import DeskRunner
from paperbot.desk import Desk
from paperbot.features import Bar

TZ = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=TZ)
CALL = {"symbol": "SPY", "position": "1x SPY 101 call 12-14", "direction": "up", "expires_today": True}


class Minutes:
    def __init__(self, closes, start=NOW - timedelta(minutes=10)):
        self.bars = [Bar(start + timedelta(minutes=i), c, c + 0.1, c - 0.1, c, 100) for i, c in enumerate(closes)]

    def minutes(self, symbol, sessions=1):
        return self.bars, None


def snaps(monkeypatch, *statuses):
    """desk.build stand-in: one snapshot per call, with the given status for an up trade."""
    out = []
    for st in statuses:
        s = snap()
        s["alignment"]["up"] = {"direction": "up", "status": st, "room": None,
                                "conflicts": [{"id": "4h.F1", "tf": "4h", "major": True, "text": "4h is bearish"}] if st == "against" else []}
        out.append(s)
    monkeypatch.setattr(dw.desk, "build", lambda *a, **k: out.pop(0))


def test_it_alerts_once_on_start_and_then_only_on_changes(tmp_path, monkeypatch):
    snaps(monkeypatch, "clear", "clear", "against")
    w, sent = dw.Watch(tmp_path), []
    send = lambda t, m, p: sent.append((t, m, p))  # noqa: E731
    w.step(Minutes([100] * 5), [CALL], [], NOW, send=send)
    w.step(Minutes([100] * 5), [CALL], [], NOW + timedelta(minutes=5), send=send)
    w.step(Minutes([100] * 5), [CALL], [], NOW + timedelta(minutes=10), send=send)
    assert [m for _, m, _ in sent] == [
        "Watching 1x SPY 101 call 12-14 (day trade): bigger charts clear for a call/long",
        "1x SPY 101 call 12-14: bigger charts now against (were clear): 4h is bearish"]
    assert sent[1][0] == "AI desk: SPY" and sent[1][2] == "high"
    assert [r["kind"] for r in w.log()] == ["start", "status"]


def test_a_plan_you_took_is_followed_to_its_stop_once(tmp_path, monkeypatch):
    snaps(monkeypatch, "clear", "clear")
    w = dw.Watch(tmp_path)
    w.desk.add_plan({"id": "p1", "symbol": "SPY", "direction": "up", "stop": 99.5, "target": 103.0,
                     "until": (NOW + timedelta(hours=1)).timestamp(), "took": (NOW - timedelta(minutes=10)).timestamp()})
    m = Minutes([100, 100.2, 99.4, 99.8])  # the 3rd minute closes under the stop
    first = w.step(m, [CALL], [], NOW)
    again = w.step(m, [CALL], [], NOW + timedelta(minutes=5))
    stop = [r for r in first if r["kind"] == "plan_stop"]
    assert len(stop) == 1 and "stop 99.50 was closed through: 1m close 99.40 at 09:52 ET" in stop[0]["text"]
    assert not [r for r in again if r["kind"].startswith("plan")] and w.desk.plans()[0]["done"] == "stop"


def test_a_plans_time_limit_ends_it(tmp_path, monkeypatch):
    snaps(monkeypatch, "clear")
    w = dw.Watch(tmp_path)
    w.desk.add_plan({"id": "p2", "symbol": "SPY", "direction": "up", "stop": 99.0, "target": 103.0,
                     "until": (NOW - timedelta(minutes=1)).timestamp(), "took": (NOW - timedelta(minutes=10)).timestamp()})
    rows = w.step(Minutes([100, 100.1]), [CALL], [], NOW)
    assert any(r["kind"] == "plan_time" and "time limit ended at 09:59 ET; price 100.10" in r["text"] for r in rows)


def test_the_ai_is_asked_on_a_guard_exit_within_its_limits(tmp_path, monkeypatch):
    snaps(monkeypatch, *["clear"] * 4)
    w, calls = dw.Watch(tmp_path), []

    def ai(snap_, position, plan, trigger):
        calls.append(trigger)
        return {"verdict": "at_risk", "text": f"{position['position']}: AI says at risk. 4h structure down"}

    exit_ = {"kind": "exit", "symbol": "SPY", "t": NOW.timestamp() - 30, "text": "closed under the floor"}
    rows = w.step(Minutes([100] * 3), [CALL], [exit_], NOW, ai_check=ai)
    w.step(Minutes([100] * 3), [CALL], [exit_], NOW + timedelta(minutes=1), ai_check=ai)  # the same event: not again
    later = {**exit_, "t": NOW.timestamp() + 200}
    w.step(Minutes([100] * 3), [CALL], [later], NOW + timedelta(minutes=4), ai_check=ai)  # a new one, inside the cooldown
    assert calls == ["guard EXIT: closed under the floor"]
    assert [r["title"] for r in rows if r["kind"] == "ai"] == ["AI desk check: SPY"]
    w.set(ai=False)
    w.step(Minutes([100] * 3), [CALL], [{**exit_, "t": NOW.timestamp() + 900}], NOW + timedelta(minutes=16), ai_check=ai)
    assert len(calls) == 1


def test_stale_guard_positions_are_not_watched(tmp_path):
    (tmp_path / "guard.json").write_text(json.dumps({"updated": (NOW - timedelta(minutes=30)).isoformat(),
                                                     "positions": [{"symbol": "SPY", "bullish": True, "position": "x"}]}))
    assert dw.fresh_positions(tmp_path, NOW) == ([], [])
    (tmp_path / "guard.json").write_text(json.dumps({"updated": (NOW - timedelta(minutes=1)).isoformat(),
                                                     "positions": [{"symbol": "SPY", "bullish": True, "position": "x"}]}))
    assert dw.fresh_positions(tmp_path, NOW)[0][0]["direction"] == "up"
    assert dw.mode_for({"position": "100 SPY shares"}) == "swing" and dw.mode_for(CALL) == "day"


# ----- the AI's check -----

def test_the_ai_verdict_is_checked_by_code():
    s = snap()
    plan = {"direction": "up", "stop": 99.5, "target": 103.0}
    errors, card = watch_graph.check({"verdict": "intact", "cite": ["5m.F1", "5m.F2"]}, s, CALL, plan)
    assert errors == [] and card["text"].startswith("1x SPY 101 call 12-14: AI says plan intact. 5m structure up")
    errors, _ = watch_graph.check({"verdict": "broken", "cite": ["5m.F1"]}, s, CALL, plan)
    assert any("broken needs" in e for e in errors)
    errors, _ = watch_graph.check({"verdict": "broken", "cite": ["P.STOP"]}, s, CALL, {**plan, "stop": 100.5})
    assert errors == []  # price 100 is under the stop 100.5
    errors, _ = watch_graph.check({"verdict": "intact", "cite": ["5m.F1", "5m.F2"]}, s, CALL, {**plan, "stop": 100.5})
    assert any("can't be intact" in e for e in errors)
    errors, _ = watch_graph.check({"verdict": "at_risk", "cite": ["4h.F1", "XX"]}, s, CALL, None)
    assert errors == ["unknown IDs: XX"]


def test_the_check_graph_retries_once_then_gives_up():
    ask = Script({"verdict": "intact", "cite": ["4h.F1"]}, {"verdict": "at_risk", "cite": ["4h.F1"]})
    got = watch_graph.ai_check(ask)(snap(), CALL, None, "guard EXIT: x")
    assert got["verdict"] == "at_risk" and "intact needs two cited facts" in ask.asked[1]
    bad = Script({"verdict": "intact", "cite": []}, {"verdict": "intact", "cite": []})
    assert "failed code's checks" in watch_graph.ai_check(bad)(snap(), CALL, None, "x")["error"]


def test_took_it_saves_the_plan_for_the_watch(tmp_path):
    d = Desk(tmp_path)
    r = DeskRunner(d, lambda: Script(dict(GOOD)), lambda s: 100.0, lambda: datetime(2026, 12, 11, 11, 0, tzinfo=TZ))
    rid = r.start(snap(), "up", wait=True)
    r.decide(rid, "took")
    p = d.plans()[0]
    assert p["id"] == rid and p["direction"] == "up" and p["stop"] == 98.5 and p["target"] == 103.0 and p["done"] is None


def test_the_watch_route(tmp_path, monkeypatch):
    import yaml
    from pathlib import Path
    from starlette.testclient import TestClient

    from paperbot.web import server

    base = yaml.safe_load(Path("config.yaml").read_text())
    base["log_dir"] = str(tmp_path / "logs")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(base))
    web = TestClient(server.create_app(path, token="t0k"), base_url="http://127.0.0.1")
    r = web.get("/api/desk/watch").json()
    assert r["settings"] == {"enabled": True, "ai": True} and r["every_minutes"] == 5
    assert web.post("/api/desk/watch", json={"enabled": False}).status_code == 403
    r = web.post("/api/desk/watch", json={"enabled": False}, headers={"X-Paperbot-Token": "t0k"}).json()
    assert r["settings"] == {"enabled": False, "ai": True}
