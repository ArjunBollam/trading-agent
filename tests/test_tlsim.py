"""The trend line strategy simulator (paperbot/tlsim.py): the video's rules, no look-ahead, exits, option prices, live."""

from __future__ import annotations

import json
import random
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from paperbot import tlsim
from paperbot.features import Bar

TZ = ZoneInfo("America/New_York")
DAY = date(2026, 11, 25)


def session(seed: int, n: int = 391, start: float = 600.0) -> list[Bar]:
    """A random-walk regular session of 1-minute candles from 9:30, trending in stretches so lines form and break."""
    rnd = random.Random(seed)
    out, p, drift = [], start, 0.0
    t0 = datetime.combine(DAY, time(9, 30), tzinfo=TZ)
    for i in range(n):
        if i % 40 == 0:
            drift = rnd.choice((-0.04, 0.0, 0.04))
        o = p
        c = o + drift + rnd.gauss(0, 0.12)
        h = max(o, c) + abs(rnd.gauss(0, 0.05))
        lo = min(o, c) - abs(rnd.gauss(0, 0.05))
        out.append(Bar(t0 + timedelta(minutes=i), round(o, 2), round(h, 2), round(lo, 2), round(c, 2), 1000))
        p = c
    return out


def test_stochastic_is_tradingviews_with_the_videos_settings():
    bars = session(1, 30)
    k, d = tlsim.stochastic(bars, 5, 3, 3)
    raw = []
    for i in range(4, 30):
        hh, ll = max(b.h for b in bars[i - 4:i + 1]), min(b.l for b in bars[i - 4:i + 1])
        raw.append(100 * (bars[i].c - ll) / (hh - ll))
    assert k[:6] == [None] * 6 and k[6] == pytest.approx(sum(raw[0:3]) / 3) and k[29] == pytest.approx(sum(raw[-3:]) / 3)
    assert d[8] == pytest.approx(sum(k[6:9]) / 3) and d[7] is None


@pytest.mark.parametrize("seed", range(6))
def test_lines_and_trades_never_use_candles_from_later(seed):
    """Cut the session at any candle: every line drawn by then, every signal and every entry up to then are the same as
    with the whole day's candles. Nothing is decided on a candle that hadn't closed."""
    bars = session(seed)
    full = tlsim.run_day(bars)
    assert full.lines and full.signals
    for cut in (60, 150, 240, 330):
        part = tlsim.run_day(bars[:cut])
        t_cut = int(bars[cut - 1].t.timestamp())
        key = lambda x: (x.id, x.side, x.basis, x.t1, x.p1, x.t2, x.p2, x.born)  # noqa: E731
        assert [key(x) for x in part.lines] == [key(x) for x in full.lines if x.born <= t_cut]
        assert [(s.i, s.kind, s.side, s.stop) for s in part.signals] == [(s.i, s.kind, s.side, s.stop) for s in full.signals if s.i < cut]
        for v in tlsim.VARIANTS:
            done = [t for t in full.trades[v] if t.exit_i is not None and t.exit_i < cut]
            assert [(t.entry_i, t.exit_i, t.why) for t in part.trades[v] if t.why] == [(t.entry_i, t.exit_i, t.why) for t in done]


@pytest.mark.parametrize("seed", range(8))
def test_every_signal_follows_the_videos_rules(seed):
    bars = session(seed + 10)
    res = tlsim.run_day(bars)
    lines = {x.id: x for x in res.lines}
    for s in res.signals:
        if s.kind in ("C", "T"):
            continue  # C's signals are on the line keeper's lines: test_strategy_c_is_the_charts_tabs_break_and_retest
        b, ln = bars[s.i], lines[s.line]
        here = ln.p1 + ln.slope * (s.t - ln.t1) / 60
        assert ln.born <= s.t and ln.t2 + 5 * 60 <= ln.born  # drawn before, from swing points known by then
        assert time(9, 45) <= (b.t + timedelta(minutes=1)).time() <= time(15, 30)
        assert abs(s.entry - s.stop) >= 0.05 and s.entry == b.c
        if s.kind == "A" and s.side == "long":
            assert ln.side == "support" and b.c > here and res.k[s.i - 1] < 20 <= res.k[s.i] and s.stop < here
        if s.kind == "A" and s.side == "short":
            assert ln.side == "resistance" and b.c < here and res.k[s.i - 1] > 80 >= res.k[s.i] and s.stop > here
        if s.kind == "B" and s.side == "long":
            assert ln.side == "resistance" and b.c > here and b.c > b.o and s.stop == round(here - 0.01, 2)
        if s.kind == "B" and s.side == "short":
            assert ln.side == "support" and b.c < here and b.c < b.o and s.stop == round(here + 0.01, 2)
        assert (ln.side == "support") == (ln.p2 > ln.p1)  # rising under the lows, falling over the highs


def test_exits_stop_first_gaps_at_the_open_and_the_close_at_1555():
    t0 = datetime.combine(DAY, time(15, 50), tzinfo=TZ)
    bar = lambda m, o, h, lo, c: Bar(t0 + timedelta(minutes=m), o, h, lo, c, 1)  # noqa: E731
    both = [bar(0, 100, 100, 100, 100), bar(1, 100, 102.5, 98.9, 101)]
    assert tlsim.exit_of(both, 1, "long", 99.0, 102.0, time(15, 55)) == (1, 99.0, "stop")  # both in one candle: the stop
    gap = [bar(0, 100, 100, 100, 100), bar(1, 98.5, 99.5, 98.0, 99.2)]
    assert tlsim.exit_of(gap, 1, "long", 99.0, 102.0, time(15, 55)) == (1, 98.5, "stop")  # opened past it: the open
    up = [bar(0, 100, 100, 100, 100), bar(1, 102.4, 102.6, 102.2, 102.5)]
    assert tlsim.exit_of(up, 1, "long", 99.0, 102.0, time(15, 55)) == (1, 102.4, "target")
    late = [bar(m, 100, 100.2, 99.8, 100.1) for m in range(6)]
    assert tlsim.exit_of(late, 1, "long", 99.0, 102.0, time(15, 55)) == (4, 100.1, "time")  # the 15:54 candle's close
    assert tlsim.exit_of(late[:3], 1, "short", 101.0, 98.0, time(15, 55)) is None  # still open
    assert tlsim.session_times(time(13), tlsim.Params()) == (time(12, 30), time(12, 55))  # a half day


def test_each_trade_is_priced_on_its_0dte_option():
    t0 = int(datetime.combine(DAY, time(10, 0), tzinfo=TZ).timestamp())
    tr = tlsim.Trade("A2", "A", "long", 30, t0, 600.4, 600.0, 601.2, 0.4, 1, "", exit_i=40, exit_t=t0 + 600, exit=601.2, why="target")
    assert tlsim.option_symbol(DAY, "C", 600) == "SPY261125C00600000"
    chains = {"SPY261125C00600000": [[t0 - 60, 1.0, 1.1, 0.9, 1.05, 10], [t0, 1.05, 1.2, 1.0, 1.10, 10], [t0 + 540, 1.5, 1.6, 1.4, 1.55, 5]]}
    tlsim.price_trade(tr, DAY, chains)
    assert tr.option == {"symbol": "SPY261125C00600000", "strike": 600, "right": "C", "entry": 1.11, "exit": 1.54, "pnl": 43.0}
    gap = tlsim.Trade("A2", "A", "short", 30, t0, 600.4, 600.8, 599.6, 0.4, 1, "", exit_i=50, exit_t=t0 + 1200, why="stop")
    chains = {"SPY261125P00601000": [[t0, 2.0, 2.1, 1.9, 2.0, 3]]}  # the nearest strike (600) never traded; the next did
    tlsim.price_trade(gap, DAY, chains)
    assert gap.option["strike"] == 601 and gap.option["entry"] == 2.01 and gap.option["exit"] is None and gap.option["pnl"] is None


def test_a_stop_inside_a_candle_is_priced_where_spy_reached_it_not_at_the_close():
    """SPY's 12:00 candle touched a call's stop at its low and closed back up: the option's close (1.88, above the 1.64
    entry) would show a stopped trade in profit. The stop is at SPY's low, so the call is at its low then."""
    t0 = int(datetime.combine(DAY, time(12, 0), tzinfo=TZ).timestamp())
    spy = Bar(datetime.fromtimestamp(t0, TZ), 746.40, 746.60, 746.00, 746.50, 1)
    tr = tlsim.Trade("A2", "A", "long", 1, t0 - 60, 746.30, 746.00, 746.90, 0.3, 1, "", exit_i=2, exit_t=t0, exit=746.00, why="stop")
    chains = {"SPY261125C00746000": [[t0 - 60, 1.6, 1.65, 1.6, 1.63, 9], [t0, 1.70, 1.95, 1.40, 1.88, 9]]}
    tlsim.price_trade(tr, DAY, chains, spy)
    assert tr.option["exit"] == 1.39 and tr.option["pnl"] < 0  # the option's low, a cent worse
    put = tlsim.Trade("A2", "A", "short", 1, t0 - 60, 746.30, 746.60, 745.70, 0.3, 1, "", exit_i=2, exit_t=t0, exit=746.60, why="stop")
    chains = {"SPY261125P00746000": [[t0 - 60, 1.6, 1.65, 1.6, 1.63, 9], [t0, 1.70, 1.95, 1.40, 1.50, 9]]}
    tlsim.price_trade(put, DAY, chains, spy)
    assert put.option["exit"] == 1.39  # SPY's high is the put's low
    mid = tlsim.Trade("A2", "A", "long", 1, t0 - 60, 746.0, 745.0, 746.3, 1.0, 1, "", exit_i=2, exit_t=t0, exit=746.30, why="target")
    chains = {"SPY261125C00746000": [[t0 - 60, 1.6, 1.65, 1.6, 1.63, 9], [t0, 1.70, 1.95, 1.40, 1.88, 9]]}
    tlsim.price_trade(mid, DAY, chains, spy)
    assert mid.option["exit"] == pytest.approx(1.40 + 0.5 * 0.55 - 0.01, abs=0.006)  # halfway up SPY's range, halfway up the option's


def test_the_summary_counts_option_dollars_and_says_what_was_unpriced():
    res = tlsim.run_day(session(3))
    for ts in res.trades.values():
        for t in ts:
            t.option = {"symbol": "x", "strike": 600, "right": "C", "entry": 1.0, "exit": 1.5 if t.why == "target" else 0.6,
                        "pnl": 50.0 if t.why == "target" else -40.0}
    s = tlsim.summarize([tlsim.day_json(DAY, res)])
    for v, r in s["variants"].items():
        done = [t for t in res.trades[v] if t.why]
        assert r["trades"] == len(done) and r["dollars"] == sum(t.option["pnl"] for t in done)
        assert r["wins"] == sum(1 for t in done if t.why == "target")
    assert s["days"][0]["date"] == DAY.isoformat()


def test_live_takes_each_trade_once_at_the_quote_and_closes_it(tmp_path):
    """Paper only: an entry on the newest closed candle is recorded with the option's ask, the exit with its bid."""
    for seed in range(4, 40):  # a random session with a bounce trade that ends at its stop or target
        bars = session(seed)
        t = next((t for t in tlsim.run_day(bars).trades["A2"] if t.why in ("stop", "target")), None)
        if t:
            break
    quotes = {"buy": (1.20, 1.25), "sell": (1.60, 1.65)}
    phase = {"now": "buy"}
    quote = lambda sym: quotes[phase["now"]]  # noqa: E731
    first = tlsim.live_step(tmp_path, bars[:t.entry_i + 1], bars[t.entry_i].t + timedelta(minutes=1), None, quote)
    assert any("A: bounce, 2:1" in s for s in first)
    again = tlsim.live_step(tmp_path, bars[:t.entry_i + 1], bars[t.entry_i].t + timedelta(minutes=1, seconds=30), None, quote)
    assert not any("A: bounce, 2:1" in s for s in again)  # the same candle again: no second trade
    phase["now"] = "sell"
    tlsim.live_step(tmp_path, bars[:t.exit_i + 1], bars[t.exit_i].t + timedelta(minutes=1), None, quote)
    state = json.loads((tmp_path / f"live-{DAY.isoformat()}.json").read_text())
    live = state["trades"]["A2"][0]
    assert (live["entry_t"], live["exit_t"], live["why"]) == (t.entry_t, t.exit_t, t.why)
    assert live["option"]["entry"] == 1.25 and live["option"]["exit"] == 1.60 and live["option"]["pnl"] == 35.0
    view = tlsim.live_view(tmp_path, bars[:t.exit_i + 1], None)
    assert view["live"] and view["trades"]["A2"][0]["entry_t"] == t.entry_t and view["lines"]


def test_the_page_routes(tmp_path):
    from starlette.testclient import TestClient

    from paperbot.web.server import create_app

    import yaml

    raw = yaml.safe_load(open("config.yaml"))
    raw["log_dir"] = str(tmp_path / "logs")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    client = TestClient(create_app(path, token="t0k"), base_url="http://127.0.0.1")
    assert client.get("/api/tlsim").json() == {"ready": False}
    assert client.get("/api/tlsim/day?date=2026-11-25").status_code == 404
    assert client.get("/api/tlsim/day?date=../../etc").status_code == 400
    folder = tmp_path / "logs" / "tlsim"
    (folder / "days").mkdir(parents=True)
    res = tlsim.run_day(session(5))
    (folder / "days" / "2026-11-25.json").write_text(json.dumps(tlsim.day_json(DAY, res)))
    (folder / "summary.json").write_text(json.dumps(tlsim.summarize([tlsim.day_json(DAY, res)])))
    day = client.get("/api/tlsim/day?date=2026-11-25").json()
    assert len(day["bars"]) == 391 and day["lines"] and set(day["trades"]) == set(tlsim.VARIANTS)
    assert client.get("/api/tlsim").json()["ready"] is True


@pytest.mark.parametrize("kind", ["C", "T"])
@pytest.mark.parametrize("seed", range(6))
def test_strategy_c_is_the_charts_tabs_break_and_retest(seed, kind):
    """C enters where the Charts tab's own tracker (trendlines.track) says "Retest held" on a line keeper line, on the
    candles closed by then, and leaves on the first close through its trailing floor (the guard's rule) or at 15:55."""
    from paperbot.trendlines import line_from_json, track

    bars = session(seed + 20)
    res = tlsim.run_day(bars)
    lines, marks = (res.klines, res.kmarks) if kind == "C" else (res.alines, res.amarks)  # T: Tori Trades, auto lines
    recs = {r["id"]: r for r in lines}
    assert lines and any(m["stage"] == "confirmed" for m in marks)
    for t in res.trades[kind]:
        r = recs[t.line]
        assert r["born"] < t.entry_t and (r["end"] is None or r["end"] >= t.entry_t)  # drawn before the entry candle
        d = {"id": "x", "kind": "trend", "t1": r["t1"], "p1": r["p1"], "t2": r["t2"], "p2": r["p2"],
             "clock": "rth", "extend": True}
        stages = track(line_from_json(d, TZ), bars[:t.entry_i + 1], 0.1)
        assert stages[-1].stage == "confirmed" and stages[-1].index == t.entry_i
        assert (stages[-1].side == "up") == (t.side == "long") and t.target is None and t.entry == bars[t.entry_i].c
        assert time(9, 45) <= (bars[t.entry_i].t + timedelta(minutes=1)).time() <= time(15, 30)
        floor = {x[0]: x[1] for x in t.trail}
        for j in range(t.entry_i + 1, t.exit_i):  # every candle before the exit held its floor
            c = bars[j].c
            assert (c >= floor[int(bars[j].t.timestamp())]) if t.side == "long" else (c <= floor[int(bars[j].t.timestamp())])
        last = floor.get(t.exit_t)
        if t.why == "line":
            assert (bars[t.exit_i].c < last) if t.side == "long" else (bars[t.exit_i].c > last)
        else:
            assert t.why == "time" and (bars[t.exit_i].t + timedelta(minutes=1)).time() >= time(15, 55)
    for a, b in zip(res.trades[kind], res.trades[kind][1:]):
        assert b.entry_i > a.exit_i  # one at a time


def two_days(seed: int) -> list[Bar]:
    """Two regular sessions of 1-minute candles: Tuesday Nov 24 then Wednesday Nov 25."""
    first = [Bar(b.t - timedelta(days=1), b.o, b.h, b.l, b.c, b.v) for b in session(seed + 100)]
    gap = first[-1].c - 600.0
    return first + [Bar(b.t, b.o + gap, b.h + gap, b.l + gap, b.c + gap, b.v) for b in session(seed)]


@pytest.mark.parametrize("seed", range(4))
def test_5_minute_candles_trade_only_the_last_day_and_never_look_ahead(seed):
    """On 5-minute candles the day before warms up the lines and indicators; trades are only on the last day, entered on
    candles closing 9:45-15:30, and cutting the candles short changes nothing that came before the cut."""
    bars = tlsim.to_step(two_days(seed), 5)
    assert {b.t.minute % 5 for b in bars} == {0} and bars[0].t.time() == time(9, 30) and len(bars) == 156
    full = tlsim.run_day(bars, step=5)
    every = [t for ts in full.trades.values() for t in ts]
    assert every, "some trades on a random session"
    for t in every:
        b = bars[t.entry_i]
        assert b.t.date() == DAY and time(9, 45) <= (b.t + timedelta(minutes=5)).time() <= time(15, 30)
    x = tlsim.rth_minutes(bars)
    assert x[78] - x[77] == 5 and x[1] - x[0] == 5  # across the night: one candle, five regular-hours minutes
    cut = 120
    part = tlsim.run_day(bars[:cut], step=5)
    assert [(s.i, s.kind, s.side) for s in part.signals] == [(s.i, s.kind, s.side) for s in full.signals if s.i < cut]


def test_the_live_sim_builds_its_candles_from_today_and_the_warm_up_days():
    minutes = two_days(3)
    now = datetime.combine(DAY, time(11, 2, 30), tzinfo=TZ)
    five = tlsim.live_bars(minutes, time(16), now, "5m")
    assert five[-1].t == datetime.combine(DAY, time(10, 55), tzinfo=TZ)  # 11:00-11:05 hasn't closed
    assert five[0].t.date() == DAY - timedelta(days=1) and len([b for b in five if b.t.date() == DAY]) == 18
    one = tlsim.live_bars(minutes, time(16), now, "1m")
    assert one[0].t.date() == DAY and one[-1].t == datetime.combine(DAY, time(11, 1), tzinfo=TZ)
    assert tlsim.live_bars(minutes, time(16), now - timedelta(days=1, hours=3), "5m") == []  # nothing yet that day


class FakeData:
    """tlsim.Data's two calls, from fixed candles: SPY's 1-minute ones and one option's."""

    def __init__(self, spy, chains):
        self._spy, self._chains = spy, chains

    def spy(self, day, close):
        return self._spy

    def chains(self, day, close, symbols):
        return {s: self._chains.get(s, []) for s in symbols}


def test_a_manual_trade_is_priced_on_the_option_like_the_strategies_trades():
    """Manual mode: you buy at a candle's close (the option's close there, a cent worse) and sell at a later close, or
    where SPY reached your stop or target inside a candle; on 5-minute candles, the option's 5-minute candles."""
    t0 = datetime.combine(DAY, time(10, 0), tzinfo=TZ)
    spy = [Bar(t0 + timedelta(minutes=m), 600, 600.5, 599.5, 600 + m / 100, 1) for m in range(15)]
    opt = [[int((t0 + timedelta(minutes=m)).timestamp()), 2.0 + m / 10, 2.2 + m / 10, 1.8 + m / 10, 2.1 + m / 10, 5] for m in range(15)]
    data = FakeData(spy, {"SPY261125C00600000": opt})
    t = int(t0.timestamp())
    got = tlsim.manual_price(data, DAY, time(16), "1m", t, "C", 600.0, "entry")
    assert got == {"symbol": "SPY261125C00600000", "strike": 600, "right": "C", "price": 2.11}
    five = int((t0 + timedelta(minutes=5)).timestamp())
    sold = tlsim.manual_price(data, DAY, time(16), "5m", five, "C", 600.0, "exit", strike=600)
    assert sold["price"] == round(2.1 + 0.9 - 0.01, 2)  # the 10:05-10:10 candle's close is the 10:09 minute's
    stopped = tlsim.manual_price(data, DAY, time(16), "5m", five, "C", 600.0, "exit", level=599.5, strike=600)
    assert stopped["price"] == round(1.8 + 0.5 - 0.01, 2)  # SPY at its low: the call at its low (that candle's lowest minute)
    gap = tlsim.manual_price(FakeData(spy, {}), DAY, time(16), "1m", t, "P", 600.0, "entry")
    assert gap["price"] is None and gap["symbol"] == "SPY261125P00600000"


def test_the_price_route_checks_what_it_is_asked(tmp_path):
    from starlette.testclient import TestClient

    from paperbot.web.server import create_app

    import yaml

    raw = yaml.safe_load(open("config.yaml"))
    raw["log_dir"] = str(tmp_path / "logs")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    client = TestClient(create_app(path, token="t0k"), base_url="http://127.0.0.1")
    assert client.get("/api/tlsim/price?date=2026-11-25&tf=5m&t=1&right=X&spy=600&kind=entry").status_code == 400
    assert client.get("/api/tlsim/price?date=nope&tf=5m&t=1&right=C&spy=600&kind=entry").status_code == 400
    assert client.get("/api/tlsim/price?date=2026-11-25&tf=2h&t=1&right=C&spy=600&kind=entry").status_code == 400
