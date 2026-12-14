"""Timeframe alignment for the AI research tab (paperbot/desk.py): what the 1-week, 1-day, 4-hour and 1-hour charts (and,
for day trades, the 15- and 5-minute ones) say, as facts the code works out from closed candles, and whether they are
against a trade in a given direction.

Code only, no AI. Every fact names its timeframe and the candles it comes from, so it can be checked on that chart.
It reuses the signals the Charts tab draws (swing points, QQE, smart money, candle patterns, EMAs); nothing here
changes them.

A timeframe's verdict is a fixed vote (VOTES): structure (higher highs and higher lows, or lower highs and lower lows)
counts 2, and price against the 50 EMA, the 20 EMA's slope, the smart-money swing bias and the latest QQE signal count 1
each. A score of 3 or more is bullish, -3 or less bearish, anything between mixed.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timedelta

from .features import Bar, atr
from .formations import CANDLES, candles_by_bar
from .patterns import ema_series, rsi_series
from .qqe import qqe
from .smc import smart_money
from .trendlines import swings

FRAME_MINUTES = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1D": 1440, "1W": 7200}
ORDER = ("1W", "1D", "4h", "1h", "15m", "5m")
MODES = {
    # trade: the charts the trade is timed on; context: the bigger ones checked against it
    "day": {"label": "0DTE day trade", "trade": ("15m", "5m"), "context": ("1W", "1D", "4h", "1h")},
    "swing": {"label": "Swing, up to 1 week", "trade": ("1D", "4h"), "context": ("1W", "1h")},
}
SWING_N = 3  # candles each side of a swing point (as the line keeper uses)
QQE_RECENT = 20  # a QQE signal counts in the vote while it is this many candles old or less
NEAR_ATR = 0.5  # an opposing level this close (in its own timeframe's ATR) is a warning
CLOSE = time(16)
OPEN = time(9, 30)
VOTES = {"structure": 2, "ema50": 1, "ema20_slope": 1, "smc": 1, "qqe": 1}


@dataclass
class Fact:
    id: str
    tf: str
    lean: int  # +1 bullish, -1 bearish, 0 neither
    text: str


@dataclass
class Level:
    id: str
    tf: str
    kind: str  # swing_high | swing_low | prior_high | prior_low | prior_close | ema20 | ema50 | vwap | line
    price: float
    text: str
    t: float | None = None  # epoch seconds of the candle it comes from


@dataclass
class FrameRead:
    tf: str
    candles: int
    last: float | None  # epoch seconds of the last closed candle
    close: float | None
    atr: float | None
    verdict: str  # bullish | bearish | mixed | no data
    score: int
    facts: list[Fact] = field(default_factory=list)
    levels: list[Level] = field(default_factory=list)


def _label(t: datetime, tf: str) -> str:
    if tf == "1W":
        return "week of " + t.strftime("%b %-d")
    if tf == "1D":
        return t.strftime("%b %-d")
    return t.strftime("%b %-d %H:%M")


def _num(x: float) -> str:
    return f"{x:.2f}"


def weekly(daily: list[Bar]) -> list[Bar]:
    """Daily candles into weekly ones (Monday to Friday), each stamped with its first trading day."""
    groups: dict[tuple[int, int], list[Bar]] = {}
    for b in daily:
        y, w, _ = b.t.isocalendar()
        groups.setdefault((y, w), []).append(b)
    out = []
    for k in sorted(groups):
        g = groups[k]
        out.append(Bar(g[0].t, g[0].o, max(b.h for b in g), min(b.l for b in g), g[-1].c, sum(b.v for b in g)))
    return out


def candle_end(b: Bar, tf: str) -> datetime:
    """When a candle closes: intraday ones at their interval's end (16:00 at the latest), a day at 16:00, a week at
    Friday 16:00."""
    if tf == "1D":
        return datetime.combine(b.t.date(), CLOSE, tzinfo=b.t.tzinfo)
    if tf == "1W":
        friday = b.t.date() + timedelta(days=4 - b.t.weekday())
        return datetime.combine(friday, CLOSE, tzinfo=b.t.tzinfo)
    end = b.t + timedelta(minutes=FRAME_MINUTES[tf])
    return min(end, datetime.combine(b.t.date(), CLOSE, tzinfo=b.t.tzinfo))


def closed(bars: list[Bar], tf: str, now: datetime) -> list[Bar]:
    """Only the candles that have closed by `now`: a forming candle can still change, so nothing is judged on it."""
    return [b for b in bars if candle_end(b, tf) <= now]


def _structure(bars: list[Bar], tf: str) -> tuple[int, str] | None:
    """+1 higher highs and higher lows, -1 lower highs and lower lows, 0 mixed; from the last two swing highs and lows."""
    hi, lo = swings(bars, SWING_N)
    if len(hi) < 2 or len(lo) < 2:
        return None
    h1, h2, l1, l2 = bars[hi[-2]], bars[hi[-1]], bars[lo[-2]], bars[lo[-1]]
    hh, hl = h2.h > h1.h, l2.l > l1.l
    lh, ll = h2.h < h1.h, l2.l < l1.l
    highs = f"{'higher' if hh else 'lower' if lh else 'equal'} high {_num(h2.h)} ({_label(h2.t, tf)}) after {_num(h1.h)} ({_label(h1.t, tf)})"
    lows = f"{'higher' if hl else 'lower' if ll else 'equal'} low {_num(l2.l)} ({_label(l2.t, tf)}) after {_num(l1.l)} ({_label(l1.t, tf)})"
    lean = 1 if hh and hl else -1 if lh and ll else 0
    word = "up (higher highs and higher lows)" if lean > 0 else "down (lower highs and lower lows)" if lean < 0 else "mixed"
    return lean, f"{tf} structure {word}: {highs}; {lows}"


def _swing_levels(bars: list[Bar], tf: str, price: float) -> list[Level]:
    """The nearest swing highs above price and swing lows below it that no later candle has gone through, 2 each."""
    hi, lo = swings(bars, SWING_N)
    out: list[Level] = []
    above = [j for j in reversed(hi) if bars[j].h > price and all(b.h <= bars[j].h for b in bars[j + 1:])]
    below = [j for j in reversed(lo) if bars[j].l < price and all(b.l >= bars[j].l for b in bars[j + 1:])]
    above.sort(key=lambda j: bars[j].h)
    below.sort(key=lambda j: -bars[j].l)
    for n, j in enumerate(above[:2], 1):
        out.append(Level(f"{tf}-SH{n}", tf, "swing_high", bars[j].h, f"{tf} swing high {_num(bars[j].h)} ({_label(bars[j].t, tf)})",
                         bars[j].t.timestamp()))
    for n, j in enumerate(below[:2], 1):
        out.append(Level(f"{tf}-SL{n}", tf, "swing_low", bars[j].l, f"{tf} swing low {_num(bars[j].l)} ({_label(bars[j].t, tf)})",
                         bars[j].t.timestamp()))
    return out


def read_frame(bars: list[Bar], tf: str, price: float, scan_cfg=None) -> FrameRead:
    """One timeframe's facts, levels and verdict from its closed candles; `price` is the latest price (it can be inside
    a forming candle)."""
    if len(bars) < 2 * SWING_N + 3:
        return FrameRead(tf, len(bars), None, None, None, "no data", 0,
                         [Fact(f"{tf}.none", tf, 0, f"{tf}: only {len(bars)} closed candles, too few to read")])
    last = bars[-1]
    closes = [b.c for b in bars]
    a = atr(bars, 14) or (sum(b.h - b.l for b in bars[-14:]) / min(14, len(bars)))
    facts: list[Fact] = []
    levels: list[Level] = []
    score = 0
    n = 0

    def add(lean: int, text: str, vote: str | None = None) -> None:
        nonlocal score, n
        n += 1
        facts.append(Fact(f"{tf}.F{n}", tf, lean, text))
        if vote:
            score += VOTES[vote] * lean

    st = _structure(bars, tf)
    if st:
        add(st[0], st[1], "structure")
    e20, e50 = ema_series(closes, 20), ema_series(closes, 50)
    if e50[-1] is not None:
        above = last.c > e50[-1]
        add(1 if above else -1, f"{tf} close {_num(last.c)} ({_label(last.t, tf)}) is {'above' if above else 'below'} the 50 EMA {_num(e50[-1])}", "ema50")
        levels.append(Level(f"{tf}-EMA50", tf, "ema50", e50[-1], f"{tf} 50 EMA {_num(e50[-1])}", last.t.timestamp()))
    if e20[-1] is not None and len(e20) > 3 and e20[-4] is not None:
        move = e20[-1] - e20[-4]
        lean = 0 if abs(move) < 0.05 * a else 1 if move > 0 else -1
        word = "flat" if lean == 0 else "rising" if lean > 0 else "falling"
        add(lean, f"{tf} 20 EMA {word}: {_num(e20[-4])} to {_num(e20[-1])} over the last 3 candles", "ema20_slope")
        levels.append(Level(f"{tf}-EMA20", tf, "ema20", e20[-1], f"{tf} 20 EMA {_num(e20[-1])}", last.t.timestamp()))
    sm = smart_money(bars) if len(bars) > 60 else None
    if sm is not None and sm.swing_bias:
        latest = next((s for s in reversed(sm.structures) if not s.internal), None)
        how = (f" (latest: {latest.kind} {'up' if latest.side == 'long' else 'down'} through {_num(latest.level)}, "
               f"{_label(bars[latest.index].t, tf)})") if latest else ""
        add(sm.swing_bias, f"{tf} smart-money swing bias {'bullish' if sm.swing_bias > 0 else 'bearish'}{how}", "smc")
    if sm is not None:
        z = sm.zones()
        if z:
            if price >= z["premium"][1]:
                add(-1, f"price {_num(price)} is in the {tf} premium zone (top {_num(z['premium'][0])}): the upper end of the swing range")
            elif price <= z["discount"][0]:
                add(1, f"price {_num(price)} is in the {tf} discount zone (bottom {_num(z['discount'][1])}): the lower end of the swing range")
    sigs = qqe(closes)
    if sigs and len(bars) - 1 - sigs[-1].index <= QQE_RECENT:
        s = sigs[-1]
        add(1 if s.side == "long" else -1, f"{tf} QQE {'Long' if s.side == 'long' else 'Short'} on {_label(bars[s.index].t, tf)}", "qqe")
    rsi = rsi_series(closes, 14)[-1]
    if rsi is not None:
        lean = -1 if rsi >= 70 else 1 if rsi <= 30 else 0
        note = " (overbought)" if rsi >= 70 else " (oversold)" if rsi <= 30 else ""
        add(lean, f"{tf} RSI 14 is {rsi:.1f}{note}")
    if scan_cfg is not None:
        try:
            marks = candles_by_bar(bars[-30:], scan_cfg)
        except Exception:
            marks = []
        skip = set(getattr(scan_cfg, "disabled_patterns", []) or []) | set(getattr(scan_cfg, "log_only_patterns", []) or [])
        hits = [m for m in marks if m[0] == len(bars[-30:]) - 1 and m[1] not in skip and m[1] in CANDLES]
        for _, kind, side, _ in hits[:2]:
            add(1 if side == "buy" else -1, f"{tf} last closed candle ({_label(last.t, tf)}): {CANDLES[kind][0]}")
    levels += _swing_levels(bars, tf, price)
    if tf in ("1D", "1W") and len(bars) >= 2:
        p = bars[-1]  # the last closed day (week): during a session, yesterday's (last week's)
        word = f"day ({_label(p.t, tf)})" if tf == "1D" else _label(p.t, tf)
        tag = "PD" if tf == "1D" else "PW"
        levels += [Level(f"{tf}-{tag}H", tf, "prior_high", p.h, f"last closed {word} high {_num(p.h)}", p.t.timestamp()),
                   Level(f"{tf}-{tag}L", tf, "prior_low", p.l, f"last closed {word} low {_num(p.l)}", p.t.timestamp()),
                   Level(f"{tf}-{tag}C", tf, "prior_close", p.c, f"last closed {word} close {_num(p.c)}", p.t.timestamp())]
    verdict = "bullish" if score >= 3 else "bearish" if score <= -3 else "mixed"
    return FrameRead(tf, len(bars), last.t.timestamp(), last.c, a, verdict, score, facts, levels)


WALLS = ("swing_high", "swing_low", "prior_high", "prior_low", "line")  # levels that can block a move (not closes or EMAs)


def against(reads: dict[str, FrameRead], direction: str, price: float, frames: tuple[str, ...],
            near: tuple[float, str] | None = None) -> dict:
    """Whether the timeframes in `frames` are against a trade `direction` ("up" for a call or long, "down" for a put or
    short): each conflict with its timeframe, and whether it's major (a whole timeframe pointing the other way with its
    structure, or an opposing swing point, prior high or low, or line within `near` = (points, what that is), by default
    NEAR_ATR of its own timeframe's ATR). Plus the room to the nearest opposing level on any timeframe."""
    sign = 1 if direction == "up" else -1
    conflicts: list[dict] = []
    nearest: dict | None = None
    for tf in frames:
        r = reads.get(tf)
        if r is None or r.verdict == "no data":
            continue
        if (r.verdict == "bearish" and sign > 0) or (r.verdict == "bullish" and sign < 0):
            structure = next((f for f in r.facts if " structure " in f.text and f.lean == -sign), None)
            conflicts.append({"tf": tf, "major": structure is not None, "id": structure.id if structure else f"{tf}.verdict",
                              "text": f"{tf} is {r.verdict} (score {r.score:+d})" + (f": {structure.text}" if structure else "")})
        for lv in r.levels:
            gap = (lv.price - price) * sign  # how far ahead in the trade's direction
            if gap <= 0 or lv.kind in ("ema20",):
                continue
            if nearest is None or gap < nearest["points"]:
                nearest = {"id": lv.id, "tf": tf, "price": lv.price, "points": round(gap, 2), "text": lv.text,
                           "atr": round(gap / r.atr, 2) if r.atr else None}
            limit, what = near if near else ((NEAR_ATR * r.atr, f"{NEAR_ATR} of a {tf} ATR") if r.atr else (0.0, ""))
            if lv.kind in WALLS and gap <= limit:
                conflicts.append({"tf": tf, "major": True, "id": lv.id,
                                  "text": f"{lv.text} is {gap:.2f} {'above' if sign > 0 else 'below'} price, "
                                          f"within {what} ({limit:.2f})"})
    majors = [c for c in conflicts if c["major"]]
    status = "against" if majors else "caution" if conflicts else "clear"
    return {"direction": direction, "status": status, "conflicts": conflicts, "room": nearest}


def as_dict(r: FrameRead) -> dict:
    return asdict(r)


CHART_CANDLES = {"1W": 104, "1D": 250, "4h": 120, "1h": 160, "15m": 130, "5m": 160}  # closed candles a tab chart shows
CHART_SKIP = ("ema20", "ema50", "vwap", "line")  # drawn as series (EMAs, lines) or left out (VWAP moves), not flat


def chart_series(bars: list[Bar], tf: str, read: FrameRead) -> dict:
    """What the AI desk's chart for one timeframe draws, from the same closed candles read_frame judged: the candles, the
    20 and 50 EMA, the four swing points the structure fact compares (the older high and low "H"/"L", the newer ones
    named as the fact names them: "HH"/"LH"/"EH", "HL"/"LL"/"EL"), and the timeframe's flat levels with their IDs."""
    out = {"tf": tf, "candles": [], "ema20": [], "ema50": [], "marks": [], "levels": []}
    if not bars:
        return out
    closes = [b.c for b in bars]
    e20, e50 = ema_series(closes, 20), ema_series(closes, 50)
    start = max(0, len(bars) - CHART_CANDLES.get(tf, 150))
    points: dict[int, list[tuple[str, str, float]]] = {}
    if len(bars) >= 2 * SWING_N + 3:  # read_frame reads no structure below this
        hi, lo = swings(bars, SWING_N)
        if len(hi) >= 2 and len(lo) >= 2:  # as _structure
            h1, h2, l1, l2 = hi[-2], hi[-1], lo[-2], lo[-1]
            a, b = bars[h1].h, bars[h2].h
            hw = "HH" if b > a else "LH" if b < a else "EH"
            a2, b2 = bars[l1].l, bars[l2].l
            lw = "HL" if b2 > a2 else "LL" if b2 < a2 else "EL"
            for j, side, word, p in ((h1, "high", "H", a), (h2, "high", hw, b), (l1, "low", "L", a2), (l2, "low", lw, b2)):
                points.setdefault(j, []).append((side, word, p))
            start = min(start, h1, l1)  # the points the fact names are always on the chart
    for i in range(start, len(bars)):
        b = bars[i]
        t = b.t.timestamp()
        out["candles"].append({"t": t, "o": b.o, "h": b.h, "l": b.l, "c": b.c})
        if e20[i] is not None:
            out["ema20"].append({"t": t, "v": e20[i]})
        if e50[i] is not None:
            out["ema50"].append({"t": t, "v": e50[i]})
    for j, got in sorted(points.items()):  # one mark a candle: a candle that is both swing points says both
        sides = {s for s, _, _ in got}
        out["marks"].append({"t": bars[j].t.timestamp(), "side": "high" if sides == {"high"} else "low" if sides == {"low"} else "both",
                             "text": " · ".join(w for _, w, _ in got),
                             "detail": "; ".join(f"swing {s} {_num(p)} ({_label(bars[j].t, tf)})" for s, _, p in got)})
    out["levels"] = [{"id": lv.id, "kind": lv.kind, "price": lv.price, "text": lv.text} for lv in read.levels
                     if lv.kind not in CHART_SKIP]
    return out


def frames_for(mode: str) -> tuple[str, ...]:
    m = MODES[mode]
    return tuple(tf for tf in ORDER if tf in m["trade"] or tf in m["context"])
