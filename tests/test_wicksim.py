"""The lower-wick scalp's rule and fills (paperbot/wicksim.py): no look-ahead, honest fills. No network."""

from __future__ import annotations

import inspect
from datetime import date

from paperbot import wicksim as w


def secs(prices: list[float]) -> list[tuple]:
    """One trade a second."""
    return [(k, p, p, p, p) for k, p in enumerate(prices)]


FALL = [100.0, 99.9, 99.7, 99.5, 99.4]  # a new low at second 4, with ATR 1.0 and the prior low 99.6


def test_it_waits_for_the_bounce_and_never_buys_the_low_itself():
    assert w.find(secs(FALL), 99.6, 1.0, "JUST_ABOVE") is None  # at the low: nobody knows yet that it is one
    sig = w.find(secs([*FALL, 99.45, 99.56, 99.9]), 99.6, 1.0, "JUST_ABOVE")
    assert sig == w.Signal(6, 99.4, 99.56)


def test_what_comes_later_never_changes_the_signal():
    path = [*FALL, 99.45, 99.56]
    up, down = [*path, *[100.5] * 40], [*path, *[98.0] * 40]
    for rule in w.RULES:
        for k in range(len(path), 47):
            cut = w.find(secs(up[:k]), 99.6, 1.0, rule)
            if cut:
                assert w.find(secs(up), 99.6, 1.0, rule) == cut
    assert w.find(secs(up), 99.6, 1.0, "JUST_ABOVE") == w.find(secs(down), 99.6, 1.0, "JUST_ABOVE")


def test_it_needs_an_extreme_low_and_time_left():
    path = secs([*FALL, 99.56])
    assert w.find(path, 99.3, 1.0, "JUST_ABOVE") is None  # not under the last 20 candles' low
    late = [(k + 50, *x[1:]) for k, x in enumerate(path)]
    assert w.find(late, 99.6, 1.0, "JUST_ABOVE") is None  # too little of the candle left


def test_wick_formed_needs_twice_the_body():
    assert w.find(secs([*FALL, 99.6]), 99.6, 1.0, "WICK_FORMED") is None  # wick 0.2, body 0.4
    assert w.find(secs([*FALL, 99.95]), 99.6, 1.0, "WICK_FORMED") == w.Signal(5, 99.4, 99.95)  # 0.55 and 0.05


def test_careful_fills_pay_up_and_need_a_trade_beyond_the_target():
    sig = w.Signal(10, 99.4, 99.6)  # seen at the end of second 10, at the market from second 12
    prints = [(11.5, 1.00), (12.1, 1.01), (12.6, 1.03), (20.0, 1.08), (58.5, 0.95), (59.0, 0.97)]
    f = w.fill(prints, sig, 0.05, None, careful=True)
    assert (f.entry, f.exit, f.why) == (1.03, 0.95, "time") and f.pnl == -8.0  # 1.08 touched, never beaten
    f = w.fill([*prints[:4], (21.0, 1.09), *prints[4:]], sig, 0.05, None, careful=True)
    assert (f.exit, f.why) == (1.08, "target") and f.pnl == 5.0
    best = w.fill(prints, sig, 0.05, None, careful=False)
    assert (best.entry, best.exit, best.why) == (1.00, 1.05, "target")


def test_a_new_low_stops_it_and_the_stop_waits_too():
    sig = w.Signal(10, 99.4, 99.6)
    assert w.stop_second([(10, 1, 1, 99.3, 1), (15, 1, 1, 99.4, 1), (16, 1, 1, 99.39, 1)], sig) == 16
    prints = [(12.1, 1.00), (17.5, 0.98), (18.2, 0.90), (18.9, 0.88), (30.0, 1.50), (58.5, 1.40)]
    f = w.fill(prints, sig, 0.10, 16, careful=True)
    assert (f.exit, f.why) == (0.88, "stop")  # not the 1.50 that came after it was out
    assert w.fill(prints, sig, 0.10, None, careful=True).why == "target"


def test_no_option_trade_at_entry_is_no_trade():
    assert w.fill([(40.0, 1.0)], w.Signal(10, 99.4, 99.6), 0.05, None, careful=True) is None


def test_a_day_end_to_end_and_its_summary():
    rows = [[m * 60 + s, *[100 - 0.01 * m + (0.1 if s % 2 else 0)] * 4] for m in range(25) for s in range(60)]
    last = [100.0, 99.0, 98.5, 98.6, 98.8, *[99.0] * 55]
    rows += [[25 * 60 + s, p, p, p, p] for s, p in enumerate(last)]
    asked = []

    def option(symbol, start):
        asked.append((symbol, f"{start:%H:%M}"))
        return [(s + 0.5, round(1.0 + 0.01 * s, 2)) for s in range(60)]

    got = w.run_day(date(2026, 12, 14), rows, option)
    assert got and {t["time"] for t in got} == {"09:55"} and asked[0] == ("SPY261214C00099000", "09:55")
    lines = w.summarise(got)
    one = next(x for x in lines if x["fills"] == "careful" and x["target"] == 0.05 and not x["stop"])
    assert one["trades"] >= 1 and one["win_rate"] == 100.0 and one["average"] == 5.0


def test_nothing_here_can_place_an_order():
    src = inspect.getsource(w).lower()
    assert not any(x in src for x in ("submit_order", "place_option", "place_equity", "robinhood", "orderrequest"))
