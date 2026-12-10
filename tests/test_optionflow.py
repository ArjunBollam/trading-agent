"""Options volume and big option trades on the Charts tab (paperbot/optionflow.py)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from paperbot import chartdata
from paperbot.config import ScanConfig
from paperbot.optionflow import Contract, Flow, Print, for_chart, orders

from test_chartdata import FakeMarket

TZ = ZoneInfo("America/New_York")
DAY = date(2026, 11, 25)
CALL = Contract("NVDA261127C00145000", date(2026, 11, 27), 145.0, True)
PUT = Contract("NVDA261127P00120000", date(2026, 11, 27), 120.0, False)


def at(h: int, m: int, s: float = 0.0, d: date = DAY) -> datetime:
    return datetime(d.year, d.month, d.day, h, m, tzinfo=TZ) + timedelta(seconds=s)


def sweep(t: datetime) -> list[Print]:
    """The NVDA sweep's shape: 4,272 contracts at $0.77 within 42 ms, 16 exchanges at the first millisecond."""
    first = [Print(t, 3859 // 16 + (1 if k < 3859 % 16 else 0), 0.77, f"X{k}") for k in range(16)]
    rest = [Print(t + timedelta(milliseconds=ms), n, 0.77, "M") for ms, n in ((1, 223), (2, 58), (3, 56), (31, 6), (42, 70))]
    return first + rest


class FakeSource:
    def __init__(self):
        self.calls = {"contracts": 0, "minutes": 0, "prints": 0}

    def contracts(self, underlying, exp_gte, exp_lte, strike_gte, strike_lte):
        self.calls["contracts"] += 1
        self.asked = (exp_gte, exp_lte, round(strike_gte, 2), round(strike_lte, 2))
        return [c for c in (CALL, PUT) if exp_gte <= c.expiry <= exp_lte]  # any strike: the fake chart is near 700

    def minutes(self, symbols, start, end):
        self.calls["minutes"] += 1
        rows = {CALL.symbol: [(at(9, 47), 4300.0, 0.77), (at(10, 2), 50.0, 0.9)], PUT.symbol: [(at(9, 31), 120.0, 1.5), (at(9, 47), 80.0, 1.4)]}
        return {s: [r for r in rows.get(s, []) if start <= r[0] < end] for s in symbols}

    def prints(self, symbols, start, end):
        self.calls["prints"] += 1
        p = sweep(at(9, 47, 41.92)) + [Print(at(9, 47, 42.336), 3, 0.77, "C")]
        return {s: [x for x in p if start <= x.t < end] for s in symbols if s == CALL.symbol}


def test_prints_within_50_ms_are_one_order_and_16_exchanges_make_a_sweep():
    got = orders(CALL, sweep(at(9, 47, 41.92)) + [Print(at(9, 47, 42.336), 3, 0.77, "C")])
    big, small = got
    assert (big.contracts, round(big.premium), big.prints, big.exchanges, big.span_ms) == (4272, 328944, 21, 17, 42)
    assert big.sweep and big.label() == "Calls $329K sweep"
    assert "4,272 Nov 27 $145 calls at $0.77, $328,944, 21 prints on 17 exchanges in 42 ms (a sweep)" in big.text(TZ)
    assert "whether it was bought or sold" in big.text(TZ)
    assert small.contracts == 3 and not small.sweep  # 374 ms later: another order


def test_volume_and_big_trades_land_on_their_own_candles():
    src = FakeSource()
    flow = Flow(src, TZ, background=False)
    now = at(18, 0)
    five = [at(4, 0) + timedelta(minutes=5 * k) for k in range(192)]  # 4:00-19:55, 5-minute candles
    got = for_chart(flow, "NVDA", five, 300, {DAY: 131.0}, now, TZ)
    k945, k930, k1000 = five.index(at(9, 45)), five.index(at(9, 30)), five.index(at(10, 0))
    assert got["calls"][k945] == 4300 and got["puts"][k945] == -80  # puts drawn below zero
    assert got["puts"][k930] == -120 and got["calls"][k1000] == 50
    assert got["calls"][five.index(at(9, 0))] is None  # no options trading before 9:30
    assert got["calls"][five.index(at(9, 35))] == 0  # trading hours, nothing traded: 0
    assert [(x["k"], x["name"]) for x in got["labels"]] == [(k945, "Calls $329K sweep")]  # the 3-contract order isn't big
    # on 1-minute candles: the 9:47 candle
    one = [at(9, 30) + timedelta(minutes=k) for k in range(390)]
    assert [x["k"] for x in for_chart(flow, "NVDA", one, 60, {DAY: 131.0}, now, TZ)["labels"]] == [17]
    # a finished day is fetched once; contracts expiring within 10 days, strikes within 12% of the day's first price
    assert src.calls == {"contracts": 1, "minutes": 1, "prints": 1}
    assert src.asked == (DAY, date(2026, 12, 5), 115.28, 146.72)


def test_a_big_trade_with_no_candle_of_its_own_isnt_moved_to_another():
    flow = Flow(FakeSource(), TZ, background=False)
    starts = [at(9, 30) + timedelta(minutes=k) for k in range(17)]  # candles to 9:46 only
    assert for_chart(flow, "NVDA", starts, 60, {DAY: 131.0}, at(18, 0), TZ)["labels"] == []


def test_today_is_fetched_again_after_a_minute():
    src, clock = FakeSource(), [100.0]
    flow = Flow(src, TZ, clock=lambda: clock[0], background=False)
    now = at(9, 50)
    starts = [at(9, 30) + timedelta(minutes=k) for k in range(20)]
    for_chart(flow, "NVDA", starts, 60, {DAY: 131.0}, now, TZ)
    for_chart(flow, "NVDA", starts, 60, {DAY: 131.0}, now, TZ)
    assert src.calls["minutes"] == 1
    clock[0] += 61
    got = for_chart(flow, "NVDA", starts, 60, {DAY: 131.0}, now, TZ)
    # 9:47 is the newest option minute (it may still grow), so it's read again, and its sweep counted once
    assert src.calls["minutes"] == 2 and src.calls["prints"] == 2 and [x["name"] for x in got["labels"]] == ["Calls $329K sweep"]


def test_the_chart_gets_a_pane_labels_and_a_note():
    req = chartdata.ChartRequest.from_json({"symbol": "NVDA", "tf": "5m", "sessions": 2, "option_flow": True})
    assert req.option_flow
    out = chartdata.build(FakeMarket(), ScanConfig(), TZ, req, at(18, 0), [], Flow(FakeSource(), TZ, background=False))
    pane = next(s for s in out["studies"] if s["id"] == "optvol")
    assert pane["pane"] == "optvol" and [o["key"] for o in pane["outputs"]] == ["calls", "puts"]
    times = [b[0] for b in out["bars"]]
    assert [x["name"] for x in out["option_flow"]["labels"]] == ["Calls $329K sweep"]
    assert out["option_flow"]["labels"][0]["t"] == times[[datetime.fromtimestamp(b[7], TZ) for b in out["bars"]].index(at(9, 45))]
    assert any(n.startswith("Options volume: Alpaca's option trades") and "newest 10:02 ET" in n for n in out["notes"])
    # off: nothing
    plain = chartdata.build(FakeMarket(), ScanConfig(), TZ, chartdata.ChartRequest.from_json({"symbol": "NVDA", "tf": "5m"}),
                            at(18, 0), [], Flow(FakeSource(), TZ, background=False))
    assert "option_flow" not in plain and not any(s["id"] == "optvol" for s in plain["studies"])
    # daily charts: said, not drawn
    daily = chartdata.build(FakeMarket(), ScanConfig(), TZ, chartdata.ChartRequest.from_json({"symbol": "NVDA", "tf": "1D", "option_flow": True}),
                            at(18, 0), [], Flow(FakeSource(), TZ, background=False))
    assert any("minute charts up to 1 hour" in n for n in daily["notes"])


def test_only_sweeps_of_250k_or_more_are_labelled():
    from paperbot.optionflow import MIN_PREMIUM, SWEEP_EXCHANGES

    assert (MIN_PREMIUM, SWEEP_EXCHANGES) == (250_000, 3)
    block = orders(PUT, [Print(at(11, 30, 56), 4900, 4.6, "C")])[0]  # $2.25M on one exchange: a block, not a sweep
    assert not block.sweep and block.label() == "Puts $2.3M"
    small = orders(CALL, [Print(at(9, 47, k / 1000), 300, 0.77, f"X{k}") for k in range(5)])[0]  # a sweep of $115,500
    assert small.sweep and small.premium < MIN_PREMIUM


def test_a_finished_day_is_saved_and_read_back(tmp_path):
    src = FakeSource()
    Flow(src, TZ, tmp_path, background=False).day("NVDA", DAY, 131.0, at(18, 0))
    saved = tmp_path / "NVDA_2026-11-25.json"
    assert saved.exists()
    again = FakeSource()
    day = Flow(again, TZ, tmp_path, background=False).day("NVDA", DAY, 131.0, at(18, 0))
    assert again.calls == {"contracts": 0, "minutes": 0, "prints": 0} and day.done
    assert day.volume[at(9, 47)] == [4300.0, 80.0] and [o.label() for o in day.trades] == ["Calls $329K sweep"]
    assert day.trades[0].contract == CALL and day.trades[0].t == at(9, 47, 41.92)


def test_in_the_background_the_chart_doesnt_wait(tmp_path):
    import threading

    gate = threading.Event()

    class Slow(FakeSource):
        def contracts(self, *a):
            gate.wait(5)
            return super().contracts(*a)

    flow = Flow(Slow(), TZ, tmp_path)
    starts = [at(9, 30) + timedelta(minutes=k) for k in range(390)]
    first = for_chart(flow, "NVDA", starts, 60, {DAY: 131.0}, at(18, 0), TZ)
    assert first["newest"] is None and first["loading"] == ["Nov 25"]  # said, not waited for
    gate.set()
    for _ in range(100):
        if flow.days[("NVDA", DAY)].done:
            break
        threading.Event().wait(0.02)
    later = for_chart(flow, "NVDA", starts, 60, {DAY: 131.0}, at(18, 0), TZ)
    assert later["loading"] == [] and [x["name"] for x in later["labels"]] == ["Calls $329K sweep"]


def test_a_failed_fetch_is_said_and_tried_again():
    class Down(FakeSource):
        def minutes(self, *a):
            raise ConnectionError("no network")

    clock = [0.0]
    flow = Flow(Down(), TZ, clock=lambda: clock[0], background=False)
    starts = [at(9, 30) + timedelta(minutes=k) for k in range(390)]
    got = for_chart(flow, "NVDA", starts, 60, {DAY: 131.0}, at(18, 0), TZ)
    assert got["errors"] == ["Nov 25: ConnectionError: no network"] and got["newest"] is None
    assert not flow.days[("NVDA", DAY)].done
