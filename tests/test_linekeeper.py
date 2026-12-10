"""The 1-minute line keeper (paperbot/linekeeper.py): trend lines kept drawn as the day goes on."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from paperbot.features import Bar
from paperbot.linekeeper import PREFIX, LineKeeper, _break, _parse_id, current_lines, line_id, merge_page_save
from paperbot.trendlines import Drawings

from test_chartdata import FakeMarket, web  # noqa: F401 - the web fixture

TZ = ZoneInfo("America/New_York")
T0 = datetime(2026, 11, 27, 10, 0, tzinfo=TZ)


def path(points: list[tuple[int, float]]) -> list[Bar]:
    """1-minute candles whose closes run straight between (minute, price) points, 0.05 of wick each side."""
    out = []
    for (m1, p1), (m2, p2) in zip(points, points[1:]):
        for m in range(m1, m2):
            c = p1 + (p2 - p1) * (m - m1) / (m2 - m1)
            out.append(Bar(T0 + timedelta(minutes=m), c, c + 0.05, c - 0.05, c, 1000))
    m, c = points[-1]
    out.append(Bar(T0 + timedelta(minutes=m), c, c + 0.05, c - 0.05, c, 1000))
    return out


# a top at 10:05 (103), a lower high at 10:17 (102), then down to 100 at 10:24
FALLING = [(0, 100.0), (5, 103.0), (10, 100.5), (17, 102.0), (24, 100.0)]


def at(m: int, s: int = 30) -> datetime:
    return T0 + timedelta(minutes=m, seconds=s)


def test_the_down_line_runs_from_the_top_of_the_leg_through_the_lower_high():
    fits = current_lines(path(FALLING))
    down = fits["down"]
    assert (down.a.t, round(down.pa, 2), down.b.t, round(down.pb, 2)) == (T0 + timedelta(minutes=5), 103.05,
                                                                           T0 + timedelta(minutes=17), 102.05)
    assert down.touches == 2
    # used up (its line broke), the top can't start another
    assert "down" not in current_lines(path(FALLING), {"down": {int((T0 + timedelta(minutes=5)).timestamp())}})


def test_a_line_already_broken_is_not_drawn():
    broken = FALLING + [(30, 101.5)]  # by 10:30 closes are back over the line (101.0 there)
    assert "down" not in current_lines(path(broken))


def test_lines_start_within_45_minutes_of_their_latest_swing_point():
    long = [(0, 100.0), (5, 103.0), (30, 100.5), (55, 102.0), (60, 100.0)]  # the lower high is 50 minutes after the top
    assert "down" not in current_lines(path(long))


def test_ids_fit_a_saved_line_and_say_where_they_start():
    did = line_id("down", int(T0.timestamp()), int(T0.timestamp()) + 4000 * 60)
    assert did.startswith(PREFIX) and len(did) <= 24
    assert _parse_id(did) == ("down", int(T0.timestamp()))
    assert _parse_id("ac6c86ad") == (None, 0)


def test_the_keeper_draws_redraws_and_leaves_a_broken_line_as_it_was(tmp_path):
    k, store = LineKeeper(tmp_path), Drawings(tmp_path / "drawings.json")
    store.save("SPY", [{"id": "mine", "kind": "hline", "t1": T0.timestamp(), "p1": 99.0}], TZ)
    said = k.run("SPY", path(FALLING), TZ, at(25))
    assert said == ["SPY: drew 1m down line from 10:05 (2 touches)"]
    lines = store.get("SPY")
    assert lines[0]["id"] == "mine"  # your own lines stay as they were
    down = next(d for d in lines if d["id"].startswith(PREFIX + "d"))
    assert (down["p1"], down["p2"], down["clock"], down["tf"], down["color"]) == (103.05, 102.05, "24h", "1m", "#e040fb")
    assert k.run("SPY", path(FALLING), TZ, at(26)) == []  # nothing new: nothing changes
    # a new lower high at 10:29 (101.05, right on the line's way down): redrawn through it, same id, a third touch
    more = FALLING + [(29, 101.0), (34, 99.5)]
    said = k.run("SPY", path(more), TZ, at(35))
    again = next(d for d in store.get("SPY") if d["id"] == down["id"])
    assert said == ["SPY: redrew 1m down line from 10:05 (3 touches)"] and again["t2"] == int((T0 + timedelta(minutes=29)).timestamp())
    # closes back over it: it stays where it was (its break stays on the chart), marked broken at that candle, and 10:05
    # can't start another line
    broke = more + [(40, 102.5)]
    k.run("SPY", path(broke), TZ, at(41))
    after = next(d for d in store.get("SPY") if d["id"] == down["id"])
    x = _break(again, "down", path(broke), TZ)
    assert {k: v for k, v in after.items() if k not in ("broke", "name")} == {k: v for k, v in again.items() if k != "name"}
    assert after["broke"] == int(x.t.timestamp()) and after["name"] == f"{again['name']}, broke {x.t:%H:%M}"
    assert int((T0 + timedelta(minutes=5)).timestamp()) in k.load()["SPY"]["used"]["down"]


def test_a_line_you_delete_or_move_is_yours(tmp_path):
    k, store = LineKeeper(tmp_path), Drawings(tmp_path / "drawings.json")
    k.run("SPY", path(FALLING), TZ, at(25))
    drawn = store.get("SPY")
    # moved: left where you put it, even when a new lower high would redraw it
    moved = [d | {"p1": 103.5} for d in drawn]
    store.save("SPY", moved, TZ)
    more = FALLING + [(29, 101.0), (34, 99.5)]
    k.run("SPY", path(more), TZ, at(35))
    top = int((T0 + timedelta(minutes=5)).timestamp())
    lines = store.get("SPY")
    assert lines[0] == moved[0]  # yours, where you put it
    assert [d["t1"] for d in lines[1:]] == [int((T0 + timedelta(minutes=17)).timestamp())]  # the next line starts later
    assert all(d["t1"] != top for d in lines[1:])
    # deleted: not put back, nor another line from the same top
    store.save("SPY", [], TZ)
    k.run("SPY", path(more), TZ, at(36))
    assert not [d for d in store.get("SPY") if d["id"].startswith(PREFIX + "d")]


def test_a_page_saving_a_stale_copy_doesnt_undo_the_keeper():
    old = {"id": "auto1m-dabc-c", "kind": "trend", "t1": 1, "p1": 103.05, "t2": 2, "p2": 102.05}
    new = old | {"t2": 3, "p2": 101.05}  # redrawn by the keeper since the page loaded
    fresh = {"id": "auto1m-ddef-a", "kind": "trend", "t1": 5, "p1": 99.0, "t2": 6, "p2": 98.0}  # drawn since
    mine = {"id": "you", "kind": "hline", "t1": 1, "p1": 100.0}
    current = [mine, new, fresh]
    # the page posts its own line moved and the keeper's line as it last saw it: the keeper's newest stays
    got = merge_page_save(current, [mine | {"p1": 100.5}, old], {old["id"]: old})
    assert got == [mine | {"p1": 100.5}, new, fresh]
    # you moved the keeper's line: yours
    got = merge_page_save(current, [mine, old | {"p1": 104.0}], {old["id"]: old})
    assert got[1]["p1"] == 104.0
    # you deleted it: gone (the one drawn since you looked stays)
    assert merge_page_save(current, [mine], {old["id"]: old}) == [mine, fresh]
    # an older page that doesn't say what it saw: its list as it is
    assert merge_page_save(current, [mine], None) == [mine]


def test_the_drawings_endpoint_merges_a_stale_page(web):  # noqa: F811
    line = {"id": "auto1m-dabc-c", "kind": "trend", "t1": int(T0.timestamp()), "p1": 103.05,
            "t2": int(T0.timestamp()) + 720, "p2": 102.05, "clock": "24h"}
    web.post_ok("/api/drawings", {"symbol": "SPY", "drawings": [line]})
    stale = dict(line)
    newer = line | {"t2": int(T0.timestamp()) + 1440, "p2": 101.05}
    web.post_ok("/api/drawings", {"symbol": "SPY", "drawings": [newer]})  # the keeper's redraw, as far as the page knows
    r = web.post_ok("/api/drawings", {"symbol": "SPY", "drawings": [stale], "auto_seen": {stale["id"]: stale}})
    assert r.json()["drawings"][0]["p2"] == 101.05


DAYS = [datetime(2026, 11, d, tzinfo=TZ) for d in (23, 24, 25, 27, 30)] + [datetime(2026, 12, d, tzinfo=TZ) for d in (1, 2, 3, 4)]


def hourly(points: list[tuple[int, float]]) -> list[Bar]:
    """The same shapes on 1-hour candles of the regular session, as the Regular hours chart has them: 9:30, 10:30 ...
    15:30 (half an hour), 7 a day, Thanksgiving (Nov 26) skipped."""
    one = path(points)
    out = []
    for k, b in enumerate(one):
        day, hour = divmod(k, 7)
        t = DAYS[day] + timedelta(hours=9 + hour, minutes=30)
        out.append(Bar(t, b.o, b.h, b.l, b.c, b.v))
    return out


def test_the_1h_and_4h_keepers_draw_their_own_lines(tmp_path):
    """The same rules on regular-hours 1-hour candles (a leg of at most 45 candles, points 8 or more apart), on a candle
    clock: a line through the top and the lower high, saved as auto1h-..., that moves on the same amount every candle,
    the short 15:30 one, nights and the holiday included (straight on the chart). The 1-minute keeper's lines and state
    are left alone."""
    from paperbot.linekeeper import is_keeper_id
    from paperbot.trendlines import line_from_json

    bars = hourly(FALLING)
    down = current_lines(bars, None, 60, "rth:60")["down"]
    assert (down.a.t, down.b.t) == (bars[5].t, bars[17].t) and bars[17].t.date() > bars[5].t.date()  # across nights
    store = Drawings(tmp_path / "drawings.json")
    store.save("SPY", [{"id": "mine", "kind": "hline", "t1": 0, "p1": 99.0}], TZ)
    k1 = LineKeeper(tmp_path, "1h")
    said = k1.run("SPY", bars, TZ, bars[-1].t + timedelta(hours=1, minutes=1))
    lines = {d["id"]: d for d in store.get("SPY")}
    hour = [d for d in lines.values() if d["id"].startswith("auto1h-d")]
    assert said and len(hour) == 1 and hour[0]["clock"] == "rth:60" and hour[0]["tf"] == "1h" and hour[0]["name"].startswith("1h down line")
    assert "mine" in lines and is_keeper_id(hour[0]["id"]) and is_keeper_id("auto4h-u1-2") and is_keeper_id("auto5m-d1-2")
    assert not is_keeper_id("mine")
    assert "SPY|1h" in k1.load() and "SPY" not in k1.load()  # its own state, beside the 1-minute keeper's
    # one step a candle: the same move from each candle to the next, through 15:30 (30 minutes), the nights and Nov 26
    line = line_from_json(hour[0], TZ)
    moves = {round(line.price_at(b.t) - line.price_at(a.t), 9) for a, b in zip(bars, bars[1:]) if a.t >= line.t1}
    assert len(moves) == 1
    # a page that saved before it saw the new line doesn't remove it
    assert merge_page_save(store.get("SPY"), [lines["mine"]], {})[1]["id"] == hour[0]["id"]


def test_the_15_30_hour_candle_counts_once_the_session_closes(tmp_path):
    k = LineKeeper(tmp_path, "1h")
    last = DAYS[0] + timedelta(hours=15, minutes=30)
    b = Bar(last, 1, 1, 1, 1, 1)
    assert k._end(b) == DAYS[0] + timedelta(hours=16)  # not 16:30
    assert LineKeeper(tmp_path, "5m").clock == "rth:5" and LineKeeper(tmp_path, "4h").clock == "rth:240"


def test_lines_on_the_old_extended_hours_clock_are_redrawn_on_the_new_one(tmp_path):
    """Until 2026-11-30 the 1h keeper drew on extended-hours candles: its own old lines go when it next runs; one you
    moved stays yours."""
    import json

    store = Drawings(tmp_path / "drawings.json")
    old = {"id": "auto1h-d1-2", "kind": "trend", "t1": int(DAYS[0].timestamp()) + 36000, "p1": 105.0,
           "t2": int(DAYS[1].timestamp()) + 36000, "p2": 104.0, "clock": "ext", "extend": True, "tf": "1h", "name": "1h down line"}
    moved = {**old, "id": "auto1h-d3-4", "p1": 106.0}
    store.save("SPY", [old, moved], TZ)
    at_ = lambda d: [int(d["t1"]), round(float(d["p1"]), 2), int(d["t2"]), round(float(d["p2"]), 2)]  # noqa: E731
    (tmp_path / "linekeeper.json").write_text(json.dumps({"SPY|1h": {"lines": {
        "auto1h-d1-2": {"side": "down", "at": at_(old)}, "auto1h-d3-4": {"side": "down", "at": [1, 1.0, 2, 2.0]}}}}))
    bars = hourly(FALLING)
    LineKeeper(tmp_path, "1h").run("SPY", bars, TZ, bars[-1].t + timedelta(hours=1, minutes=1))
    ids = {d["id"]: d for d in store.get("SPY")}
    assert "auto1h-d1-2" not in ids and "auto1h-d3-4" in ids
    assert all(d["clock"] == "rth:60" for k, d in ids.items() if k != "auto1h-d3-4")
    assert json.loads((tmp_path / "linekeeper.json").read_text())["SPY|1h"]["clock"] == "rth:60"


def test_a_broken_1m_line_goes_30_minutes_after_its_break(tmp_path):
    k, store = LineKeeper(tmp_path), Drawings(tmp_path / "drawings.json")
    k.run("SPY", path(FALLING), TZ, at(25))
    down = next(d for d in store.get("SPY") if d["id"].startswith(PREFIX + "d"))
    broke = FALLING + [(30, 101.5)]  # a close back over the line by 10:30
    x = _break(down, "down", path(broke), TZ)
    assert x is not None
    closed = x.t + timedelta(minutes=1)  # when the candle that went through closed
    k.run("SPY", path(broke), TZ, closed + timedelta(minutes=29, seconds=30))
    assert any(d["id"] == down["id"] for d in store.get("SPY"))  # its break is still on the chart
    k.run("SPY", path(broke), TZ, closed + timedelta(minutes=30, seconds=30))
    assert not any(d["id"].startswith(PREFIX) for d in store.get("SPY"))  # gone, and its top starts no new line
    assert k.load()["SPY"]["lines"] == {}


def test_a_broken_line_says_when_it_broke_once_and_the_page_keeps_it(tmp_path):
    """Owner's screenshot, 2026-12-03: a 1m up line from 08:37 that broke at 09:23 (pre-market) still ran solid through
    the Regular hours candles, looking like a line price was holding. Now it carries its break."""
    k, store = LineKeeper(tmp_path), Drawings(tmp_path / "drawings.json")
    k.run("SPY", path(FALLING), TZ, at(25))
    broke = FALLING + [(30, 101.5)]
    said = k.run("SPY", path(broke), TZ, at(31))
    down = next(d for d in store.get("SPY") if d["id"].startswith(PREFIX + "d"))
    x = _break(down, "down", path(broke), TZ)
    assert said == [f"SPY: 1m down line from 10:05 (2 touches), broke {x.t:%H:%M}"]
    assert k.run("SPY", path(broke), TZ, at(32)) == [] and store.get("SPY") == [down]  # said once, not renamed again
    # a page saving it back keeps the break; a moved line (the page drops "broke") is yours and has none
    assert store.save("SPY", [down], TZ)[0]["broke"] == down["broke"]
    assert "broke" not in store.save("SPY", [{k: v for k, v in down.items() if k != "broke"}], TZ)[0]
    # a break before the line's second point isn't one: refused
    assert "broke" not in store.save("SPY", [{**down, "broke": down["t2"] - 60}], TZ)[0]


def shifted(bars: list[Bar], by: timedelta) -> list[Bar]:
    return [Bar(b.t + by, b.o, b.h, b.l, b.c, b.v) for b in bars]


def test_each_day_starts_clean_and_draws_only_from_the_9_30_open(tmp_path):
    """The owner, 2026-12-08: clear the clutter and start drawing fresh as the market opens. On its first pass of a new
    day the keeper takes its old lines off (not one you moved); the 1m and 5m keepers then draw only from that day's
    candles from 9:30 ET on, so the pre-market draws nothing."""
    import json

    from paperbot.linekeeper import TODAY_ONLY

    k, store = LineKeeper(tmp_path), Drawings(tmp_path / "drawings.json")
    k.run("SPY", path(FALLING), TZ, at(25))
    old = store.get("SPY")
    assert len(old) == 1
    moved = {**old[0], "id": PREFIX + "dmine-1", "p1": 104.0}
    store.save("SPY", old + [moved], TZ)
    # Monday Nov 30, 9:14: the same shape, but pre-market (8:00-8:24) -> Friday's line goes, nothing new is drawn
    monday = datetime(2026, 11, 30, 8, 0, tzinfo=TZ) - T0
    k.run("SPY", shifted(path(FALLING), monday), TZ, datetime(2026, 11, 30, 9, 14, 30, tzinfo=TZ))
    assert [d["id"] for d in store.get("SPY")] == [moved["id"]]  # yours stays
    assert json.loads((tmp_path / "linekeeper.json").read_text())["SPY"]["day"] == "2026-11-30"
    # the same shape from 10:00 on Monday is drawn
    after_open = datetime(2026, 11, 30, 10, 0, tzinfo=TZ) - T0
    said = k.run("SPY", shifted(path(FALLING), monday) + shifted(path(FALLING), after_open), TZ,
                 datetime(2026, 11, 30, 10, 25, 30, tzinfo=TZ))
    assert said == ["SPY: drew 1m down line from 10:05 (2 touches)"]
    new = [d for d in store.get("SPY") if d["id"] != moved["id"]]
    assert len(new) == 1 and new[0]["t1"] == int(datetime(2026, 11, 30, 10, 5, tzinfo=TZ).timestamp())
    assert TODAY_ONLY == {"1m", "5m"}


def test_the_5m_keeper_draws_nothing_from_before_the_open(tmp_path):
    def five(start: datetime) -> list[Bar]:
        return [Bar(start + timedelta(minutes=5 * i), b.o, b.h, b.l, b.c, b.v) for i, b in enumerate(path(FALLING))]

    pre = five(datetime(2026, 11, 30, 4, 0, tzinfo=TZ))  # 4:00-6:00, all pre-market
    assert LineKeeper(tmp_path, "5m").run("SPY", pre, TZ, datetime(2026, 11, 30, 9, 31, tzinfo=TZ)) == []
    # the same candles from the 9:30 open are drawn
    said = LineKeeper(tmp_path / "x", "5m").run("SPY", five(datetime(2026, 11, 30, 9, 30, tzinfo=TZ)), TZ,
                                                 datetime(2026, 11, 30, 11, 40, tzinfo=TZ))
    assert said and said[0].startswith("SPY: drew 5m down line")


def test_a_line_can_start_at_the_9_31_low():
    """2026-12-08 09:38: no 1m line on SPY after the open. Cutting off the candles before 9:30 left the 9:31 low without
    the 3 candles a swing point needs on its left, and too few candles for any line. The earlier candles now count as
    its left side; only the line's points must be from 9:30 on."""
    rising = [(0, 100.0), (5, 97.0), (10, 99.5), (17, 98.0), (24, 100.0)]  # lows at minute 5 and a higher one at 17
    bars = shifted(path(rising), datetime(2026, 12, 8, 9, 26, tzinfo=TZ) - T0)  # minute 5 = 9:31
    opening = datetime(2026, 12, 8, 9, 30, tzinfo=TZ)
    assert not current_lines([b for b in bars if b.t >= opening]).get("up")  # the old cut: nothing
    up = current_lines(bars, since=opening)["up"]
    assert up.a.t == datetime(2026, 12, 8, 9, 31, tzinfo=TZ)
    # swing points from before the open don't start lines
    assert not current_lines(bars, since=datetime(2026, 12, 8, 9, 32, tzinfo=TZ)).get("up")
