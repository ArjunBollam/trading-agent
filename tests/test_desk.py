"""The AI desk tab: timeframe alignment (paperbot/htf.py, paperbot/desk.py), the trade-plan graph's checks and its
LangGraph flow (paperbot/agents/plan_graph.py, runner.py), and the tab's routes. No network: candles are made up here and
the AI is a scripted stand-in."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml
from starlette.testclient import TestClient

from paperbot import desk, htf
from paperbot.agents import plan_graph
from paperbot.agents.ask import Answer
from paperbot.agents.runner import DeskRunner
from paperbot.coach import CoachError
from paperbot.features import Bar

TZ = ZoneInfo("America/New_York")


def wave(n: int, slope: float, start: datetime, step: timedelta, base: float = 100.0) -> list[Bar]:
    """Candles on a line with swings around it: rising (slope > 0) makes higher highs and higher lows."""
    out, prev = [], base
    for i in range(n):
        c = base + slope * i + 2.0 * math.sin(i / 2.5)
        out.append(Bar(start + step * i, prev, max(prev, c) + 0.3, min(prev, c) - 0.3, c, 1000 + i))
        prev = c
    return out


def test_a_rising_chart_reads_bullish_and_a_falling_one_bearish():
    up = htf.read_frame(wave(120, 0.4, datetime(2026, 9, 1, tzinfo=TZ), timedelta(hours=1)), "1h", 150.0)
    down = htf.read_frame(wave(120, -0.4, datetime(2026, 9, 1, tzinfo=TZ), timedelta(hours=1)), "1h", 50.0)
    assert up.verdict == "bullish" and up.score >= 3
    assert down.verdict == "bearish" and down.score <= -3
    structure = next(f for f in up.facts if " structure " in f.text)
    assert structure.lean == 1 and structure.id.startswith("1h.F") and "higher high" in structure.text


def test_too_few_candles_say_so_instead_of_guessing():
    r = htf.read_frame(wave(5, 0.4, datetime(2026, 9, 1, tzinfo=TZ), timedelta(hours=1)), "4h", 100.0)
    assert r.verdict == "no data" and "too few" in r.facts[0].text


def test_a_bearish_bigger_timeframe_is_a_major_conflict_for_an_up_trade_only():
    down = htf.read_frame(wave(120, -0.4, datetime(2026, 9, 1, tzinfo=TZ), timedelta(hours=4)), "4h", 50.0)
    reads = {"4h": down}
    up_trade = htf.against(reads, "up", 50.0, ("4h",))
    down_trade = htf.against(reads, "down", 50.0, ("4h",))
    assert up_trade["status"] == "against" and any(c["major"] and c["tf"] == "4h" for c in up_trade["conflicts"])
    assert not any("is bearish" in c["text"] for c in down_trade["conflicts"])


def test_an_opposing_level_close_ahead_is_a_major_conflict():
    r = htf.FrameRead("1D", 50, None, 100.0, 2.0, "mixed", 0, [],
                      [htf.Level("1D-SH1", "1D", "swing_high", 100.6, "1D swing high 100.60")])
    a = htf.against({"1D": r}, "up", 100.0, ("1D",))
    assert a["status"] == "against" and a["conflicts"][0]["id"] == "1D-SH1"
    assert a["room"]["points"] == pytest.approx(0.6) and a["room"]["atr"] == pytest.approx(0.3)


def test_closes_and_emas_are_not_walls_and_near_can_be_set():
    r = htf.FrameRead("1W", 50, None, 100.0, 20.0, "mixed", 0, [],
                      [htf.Level("1W-PWC", "1W", "prior_close", 100.5, "last closed week close 100.50"),
                       htf.Level("1W-PWH", "1W", "prior_high", 103.0, "last closed week high 103.00")])
    wide = htf.against({"1W": r}, "up", 100.0, ("1W",))
    assert [c["id"] for c in wide["conflicts"]] == ["1W-PWH"]  # 3 points is within half a 20-point weekly ATR
    tight = htf.against({"1W": r}, "up", 100.0, ("1W",), near=(2.0, "1 of a 1h ATR"))
    assert tight["conflicts"] == [] and tight["status"] == "clear" and tight["room"]["id"] == "1W-PWC"


def test_only_closed_candles_count():
    now = datetime(2026, 12, 11, 11, 0, tzinfo=TZ)  # a Friday, 11:00
    four = [Bar(datetime(2026, 12, 11, 9, 30, tzinfo=TZ), 1, 2, 0.5, 1.5, 1)]  # the 9:30 4h candle closes 13:30
    days = [Bar(datetime(2026, 12, d, tzinfo=TZ), 1, 2, 0.5, 1.5, 1) for d in (10, 11)]
    assert htf.closed(four, "4h", now) == []
    assert [b.t.day for b in htf.closed(days, "1D", now)] == [10]
    weeks = htf.weekly([Bar(datetime(2026, 12, d, tzinfo=TZ), 1, 2 + d, 0.5, d, 1) for d in (7, 8, 9, 10, 11, 14)])
    assert [(w.t.day, w.h, w.c) for w in weeks] == [(7, 13, 11), (14, 16, 14)]
    assert htf.closed(weeks, "1W", datetime(2026, 12, 11, 16, 0, tzinfo=TZ))[-1].t.day == 7


class FakeMarket:
    """40 sessions of rising 1-minute candles (9:30-16:00) and two years of rising daily ones."""

    def __init__(self, slope: float = 0.002):
        self.slope = slope
        days, d = [], date(2026, 12, 11)
        while len(days) < 40:
            if d.weekday() < 5:
                days.append(d)
            d -= timedelta(days=1)
        self.mins: list[Bar] = []
        i = 0
        for d in reversed(days):
            t = datetime.combine(d, time(9, 30), tzinfo=TZ)
            for k in range(390):
                c = 500 + self.slope * i + 1.5 * math.sin(i / 40)
                self.mins.append(Bar(t + timedelta(minutes=k), c, c + 0.2, c - 0.2, c, 100))
                i += 1

    def minutes(self, symbol, sessions=1):
        keep = sorted({b.t.date() for b in self.mins})[-sessions:]
        return [b for b in self.mins if b.t.date() >= keep[0]], None

    def daily(self, symbol, years=5):
        out, d, c = [], date(2024, 12, 2), 400.0
        while d <= date(2026, 12, 10):
            if d.weekday() < 5:
                c += 0.2 + 3 * math.sin(len(out) / 6) / 6
                out.append(Bar(datetime.combine(d, time(0), tzinfo=TZ), c - 1, c + 2, c - 2, c, 1e6))
            d += timedelta(days=1)
        return out


def test_the_desk_reads_every_timeframe_of_each_mode():
    now = datetime(2026, 12, 11, 16, 30, tzinfo=TZ)
    day = desk.build(FakeMarket(), "spy", "day", now)
    assert day["symbol"] == "SPY" and [f["tf"] for f in day["frames"]] == ["1W", "1D", "4h", "1h", "15m", "5m"]
    assert {"5m-VWAP", "5m-HOD", "5m-LOD"} <= {lv["id"] for lv in day["levels"]}
    assert set(day["alignment"]) == {"up", "down"} and day["trade_atr"]
    swing = desk.build(FakeMarket(), "SPY", "swing", now)
    assert [f["tf"] for f in swing["frames"]] == ["1W", "1D", "4h", "1h"]
    assert not any(lv["id"] == "5m-VWAP" for lv in swing["levels"])
    ids = [f["id"] for f in day["facts"]] + [lv["id"] for lv in day["levels"]]
    assert len(ids) == len(set(ids))  # every ID names one thing


def test_unbroken_lines_on_its_timeframes_become_levels():
    now = datetime(2026, 12, 11, 16, 30, tzinfo=TZ)
    t1, t2 = datetime(2026, 12, 10, 10, 30, tzinfo=TZ).timestamp(), datetime(2026, 12, 11, 10, 30, tzinfo=TZ).timestamp()
    lines = [{"id": "auto4h-a", "kind": "trend", "t1": t1, "p1": 520.0, "t2": t2, "p2": 521.0, "clock": "rth:240", "tf": "4h", "name": "4h down line"},
             {"id": "auto4h-b", "kind": "trend", "t1": t1, "p1": 530.0, "t2": t2, "p2": 531.0, "clock": "rth:240", "tf": "4h", "broke": t2},
             {"id": "auto1m-c", "kind": "trend", "t1": t1, "p1": 510.0, "t2": t2, "p2": 511.0, "clock": "24h", "tf": "1m"}]
    snap = desk.build(FakeMarket(), "SPY", "day", now, drawings=lines)
    got = [lv for lv in snap["levels"] if lv["kind"] == "line"]
    assert [lv["id"] for lv in got] == ["4h-LN1"] and "4h down line" in got[0]["text"]


def test_time_limits_end_at_the_close_and_skip_weekends():
    fri = datetime(2026, 12, 11, 15, 50, tzinfo=TZ)
    assert desk.time_limit_end("day", 30, fri) == datetime(2026, 12, 11, 16, 0, tzinfo=TZ)
    assert desk.time_limit_end("swing", 2, fri) == datetime(2026, 12, 14, 16, 0, tzinfo=TZ)
    assert desk.time_limit_end("swing", 1, datetime(2026, 12, 12, 10, 0, tzinfo=TZ)) == datetime(2026, 12, 14, 16, 0, tzinfo=TZ)


# ----- the plan's checks -----

def snap(**over) -> dict:
    s = {
        "symbol": "SPY", "mode": "day", "mode_label": "0DTE day trade", "price": 100.0,
        "price_t": datetime(2026, 12, 11, 11, 0, tzinfo=TZ).timestamp(), "open": True, "at": 0,
        "trade_frames": ["15m", "5m"], "context_frames": ["1W", "1D", "4h", "1h"], "trade_atr": 1.0,
        "frames": [{"tf": "5m", "verdict": "bullish", "score": 4, "candles": 80,
                    "facts": [{"id": "5m.F1", "tf": "5m", "lean": 1, "text": "5m structure up"},
                              {"id": "5m.F2", "tf": "5m", "lean": 1, "text": "5m close above the 50 EMA"}]},
                   {"tf": "4h", "verdict": "bearish", "score": -3, "candles": 80,
                    "facts": [{"id": "4h.F1", "tf": "4h", "lean": -1, "text": "4h structure down"}]},
                   {"tf": "1D", "verdict": "mixed", "score": 0, "candles": 80, "facts": []}],
        "levels": [{"id": "4h-SH1", "tf": "4h", "kind": "swing_high", "price": 104.0, "text": "4h swing high 104.00"},
                   {"id": "5m-HOD", "tf": "5m", "kind": "prior_high", "price": 103.0, "text": "high of day 103.00"},
                   {"id": "1D-PDH", "tf": "1D", "kind": "prior_high", "price": 102.0, "text": "last closed day high 102.00"},
                   {"id": "5m-VWAP", "tf": "5m", "kind": "vwap", "price": 99.0, "text": "VWAP 99.00"},
                   {"id": "5m-SL1", "tf": "5m", "kind": "swing_low", "price": 98.5, "text": "5m swing low 98.50"}],
        "alignment": {"up": {"direction": "up", "status": "against", "room": None,
                             "conflicts": [{"id": "4h.F1", "tf": "4h", "major": True, "text": "4h is bearish"}]},
                      "down": {"direction": "down", "status": "clear", "room": None, "conflicts": []}},
    }
    s["facts"] = [f for fr in s["frames"] for f in fr["facts"]]
    s.update(over)
    return s


GOOD = {"decision": "plan", "direction": "up", "entry_level": "NOW", "entry_trigger": "now", "stop_level": "5m-SL1",
        "target_level": "5m-HOD", "time_limit": 30, "support": ["5m.F1", "5m.F2"], "against": ["4h.F1", "1D-PDH"],
        "no_trade_reasons": []}


def test_a_plan_that_follows_the_rules_passes_with_the_codes_own_text():
    errors, card = plan_graph.check(dict(GOOD), snap(), "either")
    assert errors == []
    assert card["rr"] == 2.0 and card["entry"]["price"] == 100.0 and card["stop"]["price"] == 98.5
    assert [x["text"] for x in card["support"]] == ["5m structure up", "5m close above the 50 EMA"]
    assert [x["text"] for x in card["against"]] == ["4h structure down", "last closed day high 102.00"]


@pytest.mark.parametrize("change, problem", [
    ({"against": ["1D-PDH"]}, "major conflicts not listed in against: 4h.F1"),
    ({"against": ["4h.F1"]}, "levels between entry and target are not listed in against: 1D-PDH 102.00"),
    ({"stop_level": "4h-SH1"}, "the stop 104.00 must be below the entry"),
    ({"support": ["5m.F1", "4h.F1"]}, "4h.F1 doesn't lean up"),
    ({"support": ["5m.F1"]}, "support needs at least two fact IDs"),
    ({"target_level": "1D-PDH", "against": ["4h.F1"]}, "reward:risk is 1.33"),
    ({"stop_level": "5m-VWAP", "target_level": "1D-PDH", "against": ["4h.F1"]}, None),
    ({"time_limit": 0}, "time_limit must be 20 to 390 minutes"),
    ({"time_limit": 19}, "time_limit must be 20 to 390 minutes"),
    ({"stop_level": "5m-VWAP", "target_level": "4h-SH1", "against": ["4h.F1", "1D-PDH"]}, None),
    ({"entry_level": "X-1"}, "entry level 'X-1' is not one of the level IDs"),
    ({"entry_level": "4h-SH1", "stop_level": "5m-HOD", "target_level": "4h-SH1"}, "more than 1.0 ATR"),
])
def test_each_rule_is_checked(change, problem):
    errors, _ = plan_graph.check({**GOOD, **change}, snap(), "either")
    if problem is None:
        assert errors == []
    else:
        assert any(problem in e for e in errors), errors


def test_code_builds_candidate_plans_that_pass_the_price_rules():
    cands = plan_graph.candidates(snap(), "up")
    assert [c["id"] for c in cands] == ["U1", "U2", "U3", "U4", "U5"]
    for c in cands:
        assert c["stop"]["price"] < c["entry"]["price"] < c["target"]["price"] and c["rr"] >= plan_graph.MIN_RR
    pick = next(c for c in cands if (c["entry"]["id"], c["stop"]["id"], c["target"]["id"]) == ("NOW", "5m-SL1", "5m-HOD"))
    assert pick["rr"] == 2.0 and [lv["id"] for lv in pick["between"]] == ["1D-PDH"]
    assert all(c["id"].startswith("D") for c in plan_graph.candidates(snap(), "down"))
    answer = {"decision": "plan", "candidate": pick["id"], "time_limit": 30, "support": ["5m.F1", "5m.F2"],
              "against": ["4h.F1", "1D-PDH"], "no_trade_reasons": []}
    errors, card = plan_graph.check(answer, snap(), "up")
    assert errors == [] and card["candidate"] == pick["id"] and card["target"]["id"] == "5m-HOD"
    errors, _ = plan_graph.check({**answer, "candidate": "U9"}, snap(), "up")
    assert errors == ["candidate 'U9' is not one of the candidate plans"]
    text = plan_graph.render(snap(), "up")
    assert f"{pick['id']} up: enter at the price now; stop 5m-SL1 98.50; target 5m-HOD 103.00; reward:risk 2.00; time limit at least 20 minutes; in the way: 1D-PDH 102.00" in text


def test_no_candidates_means_no_trade_without_asking_the_ai():
    ask = Script()
    g = graph(ask)
    cfg = {"configurable": {"thread_id": "t5"}}
    g.invoke({"snapshot": snap(trade_atr=50.0), "direction": "up", "attempts": 0}, cfg)  # every stop is too close
    card = g.get_state(cfg).values["card"]
    assert ask.asked == [] and card["status"] == "no_trade" and card["reasons"][0]["id"] == "rules"


def test_the_backtest_fixes_hold():
    # a stop half an ATR away at least, reward:risk 6 at most, 20 minutes at least, and how long a move needs
    s = snap()
    s["levels"].append({"id": "5m-X", "tf": "5m", "kind": "swing_low", "price": 99.8, "text": "5m swing low 99.80"})
    errors, _ = plan_graph.check({**GOOD, "stop_level": "5m-X", "target_level": "4h-SH1", "against": ["4h.F1", "1D-PDH", "5m-HOD"]}, s, "up")
    assert any("under 0.5 ATR" in e for e in errors) and any("over 6.0" in e for e in errors)
    assert all(c["rr"] <= plan_graph.MAX_RR for c in plan_graph.candidates(s, "up"))
    assert plan_graph.needs(snap(), 6.0) == 45 and plan_graph.needs(snap(), 1.0) == 20


def test_the_gate_blocks_a_direction_every_bigger_chart_is_against():
    s = snap()
    s["frames"][-1]["verdict"] = "bearish"  # 1D joins the 4h: both bearish, 1h has no read
    assert plan_graph.candidates(s, "up") == []
    errors, _ = plan_graph.check(dict(GOOD), s, "up")
    assert any("every bigger chart checked (4h, 1D) is bearish" in e for e in errors)


def test_a_plan_against_the_asked_direction_fails_and_no_trade_cites_facts():
    errors, _ = plan_graph.check(dict(GOOD), snap(), "down")
    assert any("asked for down" in e for e in errors)
    errors, card = plan_graph.check({**GOOD, "decision": "no_trade", "no_trade_reasons": ["4h.F1"]}, snap(), "up")
    assert errors == [] and card["status"] == "no_trade" and card["reasons"][0]["text"] == "4h structure down"


def test_the_prompt_lists_ids_conflicts_and_the_last_errors():
    text = plan_graph.render(snap(), "up", ["the stop is too tight"])
    assert "5m.F1 [+] 5m structure up" in text and "4h-SH1 104.00" in text and "4h.F1 (major)" in text
    assert "11:00 ET" in text and "the stop is too tight" in text


# ----- the graph -----

class Script:
    """A stand-in AI: hands out its answers in turn and keeps what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def __call__(self, system, schema, text):
        self.asked.append(text)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return Answer(a, "test-model", "groq", 100, 0.0)


def graph(ask, price=100.1):
    from langgraph.checkpoint.memory import InMemorySaver

    return plan_graph.make_graph(ask, lambda s: price, lambda: datetime(2026, 12, 11, 11, 0, 30, tzinfo=TZ), InMemorySaver())


def test_a_failed_answer_goes_back_with_its_errors_then_waits_for_you():
    from langgraph.types import Command

    ask = Script({**GOOD, "stop_level": "4h-SH1"}, dict(GOOD))
    g = graph(ask)
    cfg = {"configurable": {"thread_id": "t1"}}
    g.invoke({"snapshot": snap(), "direction": "up", "attempts": 0}, cfg)
    state = g.get_state(cfg)
    assert state.next == ("decide",)
    assert state.values["attempts"] == 2 and len(state.values["history"]) == 2
    assert "failed these checks" in ask.asked[1] and "must be below the entry" in ask.asked[1]
    card = state.values["card"]
    assert card["status"] == "plan" and card["expires"] - card["made"] == 180
    assert card["until"] == datetime(2026, 12, 11, 11, 30, 30, tzinfo=TZ).timestamp()
    g.invoke(Command(resume={"choice": "took"}), cfg)
    d = g.get_state(cfg).values["decision"]
    assert d["choice"] == "took" and d["drift_pct"] == pytest.approx(0.1) and not d["stale"] and not d["expired"]


def test_three_failed_answers_end_without_a_plan():
    g = graph(Script(*[{**GOOD, "support": []}] * 3))
    cfg = {"configurable": {"thread_id": "t2"}}
    g.invoke({"snapshot": snap(), "direction": "up", "attempts": 0}, cfg)
    state = g.get_state(cfg)
    assert state.next == () and state.values["card"]["status"] == "failed" and state.values["card"]["attempts"] == 3


def test_a_short_rate_limit_is_waited_out_once():
    from langgraph.checkpoint.memory import InMemorySaver

    waits = []
    ask = Script(CoachError("busy", 60), dict(GOOD))
    g = plan_graph.make_graph(ask, lambda s: 100.0, lambda: datetime(2026, 12, 11, 11, 0, tzinfo=TZ), InMemorySaver(),
                              sleep=waits.append)
    cfg = {"configurable": {"thread_id": "t4"}}
    g.invoke({"snapshot": snap(), "direction": "up", "attempts": 0}, cfg)
    assert waits == [60] and g.get_state(cfg).values["card"]["status"] == "plan"


def test_the_prompt_lists_only_levels_within_reach():
    s = snap()
    s["frames"].append({"tf": "1D", "verdict": "mixed", "score": 0, "candles": 50, "atr": 3.5, "facts": []})
    text = plan_graph.render(s, "up")
    assert "within 3.50 of price" in text and "5m-HOD 103.00" in text and "4h-SH1" not in text.split("LEVELS")[1].split("CONFLICTS")[0]


def test_an_ai_that_cant_answer_says_so():
    g = graph(Script(CoachError("Groq is busy", 600)))
    cfg = {"configurable": {"thread_id": "t3"}}
    g.invoke({"snapshot": snap(), "direction": "up", "attempts": 0}, cfg)
    card = g.get_state(cfg).values["card"]
    assert card["status"] == "ai_unavailable" and card["error"] == "Groq is busy"


def test_the_runner_records_runs_and_your_answers(tmp_path):
    d = desk.Desk(tmp_path)
    r = DeskRunner(d, lambda: Script(dict(GOOD)), lambda s: 101.0, lambda: datetime(2026, 12, 11, 11, 0, tzinfo=TZ))
    rid = r.start(snap(), "up", wait=True)
    assert r.list()[0]["status"] == "waiting"
    got = r.decide(rid, "pass")
    assert got["choice"] == "pass" and got["stale"]  # 1% from the plan's price
    assert d.runs()[0]["card"]["status"] == "plan" and d.decisions()[0]["choice"] == "pass"
    with pytest.raises(ValueError):
        r.decide(rid, "took")  # answered already


# ----- the tab -----

@pytest.fixture
def web(tmp_path, monkeypatch):
    from paperbot.web import server

    base = yaml.safe_load(Path("config.yaml").read_text())
    base["log_dir"] = str(tmp_path / "logs")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(base))
    monkeypatch.setattr(server, "market_for", lambda c: FakeMarket())
    client = TestClient(server.create_app(path, token="t0k"), base_url="http://127.0.0.1")
    client.logs = tmp_path / "logs"
    return client


def test_each_chart_marks_the_swing_points_its_structure_fact_names():
    now = datetime(2026, 12, 11, 16, 30, tzinfo=TZ)
    t1, t2 = datetime(2026, 12, 10, 10, 30, tzinfo=TZ).timestamp(), datetime(2026, 12, 11, 10, 30, tzinfo=TZ).timestamp()
    lines = [{"id": "auto4h-a", "kind": "trend", "t1": t1, "p1": 520.0, "t2": t2, "p2": 521.0, "clock": "rth:240", "tf": "4h", "name": "4h down line"}]
    snap = desk.build(FakeMarket(), "SPY", "day", now, drawings=lines, charts=True)
    assert "charts" not in desk.build(FakeMarket(), "SPY", "day", now)  # only when asked: the plan AI never sees candles
    for f in snap["frames"]:
        ch = snap["charts"][f["tf"]]
        assert ch["candles"] and all(c["t"] <= f["last"] for c in ch["candles"])  # closed candles only, as the facts
        fact = next((x["text"] for x in f["facts"] if " structure " in x["text"]), None)
        if fact is None:
            continue
        words = [m["text"] for m in ch["marks"]]
        assert len(ch["marks"]) == len({m["t"] for m in ch["marks"]})  # one mark a candle
        newer_high = "higher high" if "higher high" in fact else "lower high" if "lower high" in fact else "equal high"
        newer_low = "higher low" if "higher low" in fact else "lower low" if "lower low" in fact else "equal low"
        short = {"higher high": "HH", "lower high": "LH", "equal high": "EH", "higher low": "HL", "lower low": "LL", "equal low": "EL"}
        flat = " · ".join(words)
        assert short[newer_high] in flat and short[newer_low] in flat
        for m in ch["marks"]:  # every price a mark stands for is in the fact's text
            for part in m["detail"].split("; "):
                assert part.split(" ")[2] in fact
        assert not any(lv["kind"] in ("ema20", "ema50", "vwap", "line") for lv in ch["levels"])
    assert [ln["id"] for ln in snap["charts"]["4h"]["lines"]] == ["4h-LN1"] and snap["charts"]["4h"]["lines"][0]["points"]


def test_the_tab_is_on_the_page_and_reads_a_symbol(web):
    page = web.get("/").text
    assert 'data-tab="desk"' in page and 'id="tab-desk"' in page and "/static/desk.js" in page
    r = web.get("/api/desk?symbol=SPY&mode=swing").json()
    assert r["snapshot"]["mode"] == "swing" and "SPY" in r["symbols"] and r["modes"]["day"] == "0DTE day trade"
    assert "charts" not in r["snapshot"]
    assert set(web.get("/api/desk?symbol=SPY&mode=swing&charts=1").json()["snapshot"]["charts"]) == {"1W", "1D", "4h", "1h"}
    assert web.get("/api/desk?symbol=not a ticker").status_code == 400
    assert web.get("/api/desk?mode=forever").status_code == 400


def test_the_live_charts_frame_is_the_charts_tab_with_its_own_layout(web):
    page = web.get("/").text
    framed = web.get("/desk-charts").text
    assert 'id="desk-live"' in page and "PAPERBOT_EMBED" not in page  # the main page is as it was
    assert 'id="tab-charts"' in framed and "/static/charts.js" in framed and "{{TOKEN}}" not in framed
    head = framed[:framed.index("/static/app.js")]
    assert '"ct-state-v1": "desk-ct-state-v1"' in head and "window.Notification = N" in head  # before the page's scripts


def test_the_tab_shows_your_positions_against_the_bigger_timeframes(web):
    web.logs.mkdir(parents=True, exist_ok=True)
    (web.logs / "guard.json").write_text(json.dumps({"updated": (datetime.now(TZ) - timedelta(minutes=30)).isoformat(),
                                                    "positions": [{"symbol": "SPY", "bullish": False, "position": "1x SPY 500 put"}]}))
    assert web.get("/api/desk/positions?mode=day").json()["positions"] == []  # a guard that stopped 30 minutes ago
    (web.logs / "guard.json").write_text(json.dumps({"updated": datetime.now(TZ).isoformat(),
                                                    "positions": [{"symbol": "SPY", "bullish": False, "position": "1x SPY 500 put"}]}))
    p = web.get("/api/desk/positions?mode=day").json()["positions"][0]
    assert p["direction"] == "down" and p["alignment"]["direction"] == "down"


def test_asking_for_a_plan_needs_the_token(web):
    assert web.post("/api/desk/plan", json={"symbol": "SPY"}).status_code == 403
    assert web.post("/api/desk/decide", json={"id": "x", "choice": "took"}, headers={"X-Paperbot-Token": "t0k"}).status_code == 400
