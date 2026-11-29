"""Trend line strategy simulator: the two setups from RdY Investments' reel "Understanding Trend Lines in Trading"
(Instagram, 2025-10-25), tested on SPY's 1-minute candles with 0DTE options. Paper only: nothing here places an order.

How the video draws a line (3:40-6:36): mark the major swing points, connect at least two of them (a rising line under
higher lows, a falling line over lower highs), touching wicks or bodies, whichever gets the most touch points. More
touches make a stronger line, and a line is a zone, not an exact price. Here: a swing point is a candle with a lower low
(higher high) than the SWING candles on each side, known only once those candles have closed; among the lines through
two swing points of the last LOOKBACK minutes that no candle has closed through (by more than the zone), the one with
the most touches is drawn (then the newest, then the longest). The zone is ZONE_ATR times the 14-candle ATR each side.
Every line is drawn from candles that had closed by then: nothing looks ahead.

Strategy A, the bounce (6:38-10:54): price comes back to a valid line, the Stochastic (%K 5, smoothing 3, %D 3) dips
into oversold (below 20) and crosses back above it: buy (a call), stop under the line and the wick that touched it,
target 1 or 2 times the risk. Mirrored at a falling line with overbought (above 80): sell (a put).

Strategy B, the breakout (11:46-14:48): a falling line in a downtrend; momentum weakens (a higher low after the lowest
low under the line); a candle breaks out and closes above the line (a green candle, past the zone): buy (a call), stop
where it broke the line, target 2 times the risk. Mirrored on a rising line after a lower high: sell (a put).

What the video doesn't say, chosen here: SPY 1-minute candles, entries on candles closing 9:45 to 15:30 (30 minutes
before a half day's close), everything closed by 15:55 (5 minutes before the close), one trade at a time, a stop and a
target touched in one candle count as the stop, a stop or target past the candle's open fills at the open, and trades
risking less than Params.min_risk are skipped. Each trade is one 0DTE contract at the strike nearest the entry, bought
at the option's close on the entry candle (Alpaca 1-minute candles of real trades) and sold at an estimate of its price
when SPY reached the stop or target inside the exit candle (option_at_exit), a cent worse each way for the spread."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .features import Bar

ET = ZoneInfo("America/New_York")
SOURCE = "RdY Investments, \"Understanding Trend Lines in Trading\" (Instagram reel, 2025-10-25)"
VARIANTS = {"A1": ("A", 1.0), "A2": ("A", 2.0), "B2": ("B", 2.0), "C": ("C", 0.0), "T": ("T", 0.0)}  # C, T: no target, they ride the lines
NAMES = {"A1": "A: bounce, 1:1 target", "A2": "A: bounce, 2:1 target", "B2": "B: breakout, 2:1 target",
         "C": "C: break and retest (Charts tab)", "T": "Tori Trades: break and retest, auto lines"}
AUTO_WINDOW = 150  # minutes of candles Tori Trades' Auto trend lines are drawn from
COST = 0.01  # dollars per share each way on the option: the spread


@dataclass(frozen=True)
class Params:
    swing: int = 5  # a swing low: a lower low than the 5 candles on each side (major swing points)
    lookback: int = 150  # minutes back a line may start
    zone_atr: float = 0.15  # a line is a zone this many ATRs each side: a touch inside it counts, a close past it breaks
    atr: int = 14
    stoch: tuple[int, int, int] = (5, 3, 3)  # %K length, %K smoothing, %D smoothing (the video's custom settings)
    oversold: float = 20.0
    overbought: float = 80.0
    touch_window: int = 5  # candles back (this one included) in which price must have reached the line for a bounce
    min_risk: float = 0.05  # dollars of SPY between entry and stop, at least
    first_entry: time = time(9, 45)
    last_entry: time = time(15, 30)
    flat_at: time = time(15, 55)


TF_LABEL = {1: "1m", 5: "5m", 60: "1h", 240: "4h"}
TFS = {"1m": (1, 0), "5m": (5, 2), "1h": (60, 15), "4h": (240, 30)}  # candle minutes, earlier sessions to warm up on


def rth_minutes(bars: list[Bar]) -> list[float]:
    """Each candle's place on the regular-hours clock, in minutes from the first: 9:30-16:00 counts, nights, weekends
    and holidays don't, so a line through two candles a day apart keeps the slope the chart gives it."""
    from .trendlines import market_clock

    if not bars:
        return []
    c0 = market_clock(bars[0].t, "rth")
    return [(market_clock(b.t, "rth") - c0) / 60 for b in bars]


# ---------- indicators ----------

def _sma(xs: list[float | None], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(xs)
    for i in range(n - 1, len(xs)):
        w = xs[i - n + 1:i + 1]
        if all(v is not None for v in w):
            out[i] = sum(w) / n  # type: ignore[arg-type]
    return out


def stochastic(bars: list[Bar], k: int = 5, smooth: int = 3, d: int = 3) -> tuple[list[float | None], list[float | None]]:
    """%K (the raw stochastic smoothed over `smooth` candles) and %D (%K smoothed over `d`), as TradingView's Stoch."""
    raw: list[float | None] = [None] * len(bars)
    for i in range(k - 1, len(bars)):
        hh = max(b.h for b in bars[i - k + 1:i + 1])
        ll = min(b.l for b in bars[i - k + 1:i + 1])
        raw[i] = 50.0 if hh == ll else 100.0 * (bars[i].c - ll) / (hh - ll)
    kk = _sma(raw, smooth)
    return kk, _sma(kk, d)


def true_ranges(bars: list[Bar], n: int = 14) -> list[float]:
    """The average true range of the last `n` candles (fewer at the start), at each candle."""
    tr = [b.h - b.l if i == 0 else max(b.h - b.l, abs(b.h - bars[i - 1].c), abs(b.l - bars[i - 1].c))
          for i, b in enumerate(bars)]
    return [sum(tr[max(0, i - n + 1):i + 1]) / (i + 1 - max(0, i - n + 1)) for i in range(len(bars))]


# ---------- lines ----------

@dataclass
class Cand:
    """A line through two swing points: support (rising, under swing lows) or resistance (falling, over swing highs),
    through their wicks or their bodies."""
    side: str
    basis: str
    a: int
    b: int
    xa: float
    pa: float
    slope: float  # dollars per minute
    touches: list[int] = field(default_factory=list)
    valid: bool = True

    def at(self, x: float) -> float:
        return self.pa + self.slope * (x - self.xa)


@dataclass
class LineRec:
    """A line as the page draws it: from when it was drawn to when it broke or a better one replaced it."""
    id: int
    side: str
    basis: str
    t1: int
    p1: float
    t2: int
    p2: float
    slope: float  # dollars per minute
    touches: list[list[int]]  # [time of the touching swing point, time it was known]
    born: int  # time of the candle at whose close it was drawn
    end: int | None = None
    why: str | None = None  # "broken" | "replaced" | "expired"
    text: str = ""
    i1: int = 0  # the first point's candle (the page draws a line from it, on the regular-hours clock `x`)


@dataclass
class Signal:
    i: int
    t: int
    kind: str  # "A" | "B"
    side: str  # "long" | "short"
    entry: float
    stop: float
    line: int  # the LineRec id
    text: str


@dataclass
class Trade:
    variant: str
    kind: str
    side: str
    entry_i: int
    entry_t: int
    entry: float
    stop: float
    target: float | None  # None for C: it has no target, it rides the lines
    risk: float
    line: int
    text: str
    exit_i: int | None = None
    exit_t: int | None = None
    exit: float | None = None
    why: str | None = None  # "stop" | "target" | "time" | "line" (C: closed through its floor) | None (still open)
    spy_pnl: float | None = None
    option: dict | None = None  # {symbol, strike, right, entry, exit, pnl}
    trail: list | None = None  # C: [[t, the floor's price there], ...], the trailing stop as it moved


def _swing_price(b: Bar, side: str, basis: str) -> float:
    if side == "support":
        return b.l if basis == "wick" else min(b.o, b.c)
    return b.h if basis == "wick" else max(b.o, b.c)


def _hm(t: datetime) -> str:
    return t.strftime("%H:%M")


@dataclass
class DayResult:
    bars: list[Bar]
    k: list[float | None]
    d: list[float | None]
    lines: list[LineRec]
    signals: list[Signal]
    trades: dict[str, list[Trade]]
    first_entry: time
    last_entry: time
    flat_at: time
    klines: list[dict] = field(default_factory=list)  # C: the line keeper's lines, each version with when it was drawn
    kmarks: list[dict] = field(default_factory=list)  # C: Break / Retest held / Retest failed, on the candle each happened
    alines: list[dict] = field(default_factory=list)  # T (Tori Trades): the Auto trend lines, each with when it was drawn
    amarks: list[dict] = field(default_factory=list)  # T: its Break / Retest marks


def session_times(close: time | None, p: Params) -> tuple[time, time]:
    """The last entry and the time everything is closed, for a day that closes at `close` (13:00 on half days)."""
    if close is None or close >= time(16):
        return p.last_entry, p.flat_at
    c = datetime.combine(date(2000, 1, 3), close)
    return min(p.last_entry, (c - timedelta(minutes=30)).time()), (c - timedelta(minutes=5)).time()


def run_day(bars: list[Bar], p: Params = Params(), close: time | None = None, step: int = 1) -> DayResult:
    """The lines, signals and trades of one regular session, from its 1-minute candles (9:30 onward, oldest first)."""
    n = len(bars)
    last_entry, flat_at = session_times(close, p)
    kk, dd = stochastic(bars, *p.stoch)
    atr = true_ranges(bars, p.atr)
    zone = [p.zone_atr * a for a in atr]
    x = rth_minutes(bars)  # regular-hours minutes: candle to candle, nights and weekends don't count
    day = bars[-1].t.date() if bars else None  # trades are taken on the last day only; earlier days warm up the lines
    ts = [int(b.t.timestamp()) for b in bars]
    swings: dict[str, list[int]] = {"support": [], "resistance": []}
    cands: dict[str, list[Cand]] = {"support": [], "resistance": []}
    cur: dict[str, tuple[Cand, LineRec] | None] = {"support": None, "resistance": None}
    lines: list[LineRec] = []
    signals: list[Signal] = []
    k = p.swing

    def is_swing(j: int, side: str) -> bool:
        lo, hi = j - k, j + k
        if lo < 0 or hi >= n:
            return False
        if side == "support":
            return bars[j].l < min(b.l for b in bars[lo:j]) and bars[j].l <= min(b.l for b in bars[j + 1:hi + 1])
        return bars[j].h > max(b.h for b in bars[lo:j]) and bars[j].h >= max(b.h for b in bars[j + 1:hi + 1])

    def broken(c: Cand, m: int) -> bool:
        line = c.at(x[m])
        return bars[m].c < line - zone[m] if c.side == "support" else bars[m].c > line + zone[m]

    def touches(c: Cand, s: int, i: int) -> bool:
        return abs(_swing_price(bars[s], c.side, c.basis) - c.at(x[s])) <= zone[i]

    def add_swing(side: str, s: int, i: int) -> None:
        for c in cands[side]:  # a later swing point on an existing line is one more touch
            if c.valid and c.a <= s and s not in c.touches and touches(c, s, i):
                c.touches.append(s)
        for a in swings[side]:
            if s - a > p.lookback:
                continue
            for basis in ("wick", "body"):
                pa, pb = _swing_price(bars[a], side, basis), _swing_price(bars[s], side, basis)
                if (side == "support" and pb <= pa) or (side == "resistance" and pb >= pa):
                    continue  # support rises under higher lows, resistance falls over lower highs
                c = Cand(side, basis, a, s, x[a], pa, (pb - pa) / (x[s] - x[a]))
                if any(broken(c, m) for m in range(a, i + 1)):
                    continue
                c.touches = [q for q in swings[side] + [s] if q >= a and (q in (a, s) or touches(c, q, i))]
                cands[side].append(c)
        swings[side].append(s)

    def best(side: str, i: int) -> Cand | None:
        live = [c for c in cands[side] if c.valid and i - c.a <= p.lookback]
        return max(live, key=lambda c: (len(c.touches), c.b, -c.a)) if live else None

    def describe(c: Cand) -> str:
        pts = ", ".join(f"{_swing_price(bars[q], c.side, c.basis):.2f} ({_hm(bars[q].t)})" for q in sorted(c.touches))
        kind = "rising line under the swing lows" if c.side == "support" else "falling line over the swing highs"
        return f"{kind}, through the {'wicks' if c.basis == 'wick' else 'bodies'}: {len(c.touches)} touches, {pts}"

    def signal_at(i: int) -> Signal | None:
        b = bars[i]
        if (b.t.date() != day or not (p.first_entry <= (b.t + timedelta(minutes=step)).time() <= last_entry)
                or kk[i] is None or kk[i - 1] is None):
            return None
        sup, res = cur["support"], cur["resistance"]
        # Strategy A: the bounce, at a line drawn before the touch
        for held, side in ((sup, "long"), (res, "short")):
            if held is None:
                continue
            c, rec = held
            w = range(max(i - p.touch_window + 1, rec_index[rec.id]), i + 1)
            here = c.at(x[i])
            if side == "long":
                reached = [m for m in w if bars[m].l <= c.at(x[m]) + zone[m]]
                crossed = kk[i - 1] < p.oversold <= kk[i]
                ok = reached and crossed and b.c > here
                stop = min(min(bars[m].l for m in w), here) - 0.01
            else:
                reached = [m for m in w if bars[m].h >= c.at(x[m]) - zone[m]]
                crossed = kk[i - 1] > p.overbought >= kk[i]
                ok = reached and crossed and b.c < here
                stop = max(max(bars[m].h for m in w), here) + 0.01
            if ok and abs(b.c - stop) >= p.min_risk:
                m = reached[0]
                zone_word = "oversold, below 20" if side == "long" else "overbought, above 80"
                return Signal(i, ts[i], "A", side, b.c, round(stop, 2), rec.id,
                              f"Bounce: the {_hm(bars[m].t)} candle reached the {'rising' if side == 'long' else 'falling'} "
                              f"line ({len(c.touches)} touches, {c.at(x[m]):.2f} there); the Stochastic %K went "
                              f"{zone_word}, and crossed back {'above 20' if side == 'long' else 'below 80'} on the "
                              f"{_hm(b.t)} candle ({kk[i - 1]:.0f} to {kk[i]:.0f}), which closed at {b.c:.2f}, "
                              f"{'above' if side == 'long' else 'below'} the line ({here:.2f}).")
        # Strategy B: the breakout, through the line as it was drawn before this candle
        for held, side in ((res, "long"), (sup, "short")):
            if held is None:
                continue
            c, rec = held
            here = c.at(x[i])
            if side == "long" and not (b.c > here + zone[i] and b.c > b.o):
                continue
            if side == "short" and not (b.c < here - zone[i] and b.c < b.o):
                continue
            pts = [s for s in swings["support" if side == "long" else "resistance"] if s >= c.a]
            if len(pts) < 2:
                continue
            price = [bars[s].l if side == "long" else bars[s].h for s in pts]
            extreme = min(price[:-1]) if side == "long" else max(price[:-1])
            turned = (price[-1] > price[-2] and price[-2] == extreme) if side == "long" else (price[-1] < price[-2] and price[-2] == extreme)
            if not turned:
                continue
            stop = here - 0.01 if side == "long" else here + 0.01
            if abs(b.c - stop) < p.min_risk:
                continue
            word = "higher low" if side == "long" else "lower high"
            return Signal(i, ts[i], "B", side, b.c, round(stop, 2), rec.id,
                          f"Breakout: momentum turned, a {word} at {price[-1]:.2f} ({_hm(bars[pts[-1]].t)}) after the "
                          f"{'lowest low' if side == 'long' else 'highest high'} {price[-2]:.2f} ({_hm(bars[pts[-2]].t)}); "
                          f"the {_hm(b.t)} candle closed at {b.c:.2f}, {'above' if side == 'long' else 'below'} the "
                          f"{'falling' if side == 'long' else 'rising'} line ({here:.2f}, {len(c.touches)} touches) by more "
                          f"than its zone ({zone[i]:.2f}).")
        return None

    rec_index: dict[int, int] = {}
    for i in range(n):
        for side in ("support", "resistance"):  # swing points known at this candle's close
            j = i - k
            if j >= 0 and is_swing(j, side):
                add_swing(side, j, i)
                held = cur[side]  # a new touch on the line being drawn
                if held and j in held[0].touches and all(q[0] != ts[j] for q in held[1].touches):
                    held[1].touches.append([ts[j], ts[i]])
        if i >= 1:
            sig = signal_at(i)
            if sig:
                signals.append(sig)
        for side in ("support", "resistance"):
            for c in cands[side]:
                if c.valid and broken(c, i):
                    c.valid = False
            held = cur[side]
            if held and not held[0].valid:
                held[1].end, held[1].why = ts[i], "broken"
                cur[side] = None
            pick = best(side, i)
            held = cur[side]
            if held and pick is not held[0]:
                held[1].end, held[1].why = ts[i], ("replaced" if pick else "expired")
                cur[side] = None
            if pick and cur[side] is None:
                rec = LineRec(len(lines) + 1, side, pick.basis, ts[pick.a], round(pick.pa, 4), ts[pick.b],
                              round(pick.at(x[pick.b]), 4), round(pick.slope, 6),
                              [[ts[q], ts[i]] for q in sorted(pick.touches)], ts[i], text=describe(pick), i1=pick.a)
                lines.append(rec)
                rec_index[rec.id] = i
                cur[side] = (pick, rec)
    trades = {v: simulate(bars, signals, kind, r, flat_at, v, step) for v, (kind, r) in VARIANTS.items() if kind in ("A", "B")}
    klines, kmarks, csignals, trades["C"] = run_c(bars, p, last_entry, flat_at, step=step)
    alines, amarks, tsignals, trades["T"] = run_c(bars, p, last_entry, flat_at, "auto", "T", step)
    signals = sorted(signals + csignals + tsignals, key=lambda s: (s.i, s.kind))
    return DayResult(bars, kk, dd, lines, signals, trades, p.first_entry, last_entry, flat_at, klines, kmarks, alines, amarks)


def exit_of(bars: list[Bar], start: int, side: str, stop: float, target: float, flat_at: time, step: int = 1
            ) -> tuple[int, float, str] | None:
    """Where a trade entered at the close of candle `start - 1` ends: at its stop or target, or at the close of the
    candle that ends at `flat_at`. A stop and a target touched in one candle count as the stop; past the open, at the
    open. None while it's still open (live)."""
    for j in range(start, len(bars)):
        b = bars[j]
        if side == "long":
            if b.l <= stop:
                return j, min(stop, b.o), "stop"
            if b.h >= target:
                return j, max(target, b.o), "target"
        else:
            if b.h >= stop:
                return j, max(stop, b.o), "stop"
            if b.l <= target:
                return j, min(target, b.o), "target"
        if (b.t + timedelta(minutes=step)).time() >= flat_at or b.t.date() != bars[start - 1].t.date():
            return j, b.c, "time"
    return None


def simulate(bars: list[Bar], signals: list[Signal], kind: str, reward: float, flat_at: time, variant: str,
             step: int = 1) -> list[Trade]:
    """One trade at a time: each signal of this kind while flat opens one, at the signal candle's close."""
    out: list[Trade] = []
    free_from = 0
    for s in signals:
        if s.kind != kind or s.i < free_from:
            continue
        risk = abs(s.entry - s.stop)
        target = round(s.entry + reward * risk if s.side == "long" else s.entry - reward * risk, 2)  # the price shown is the one used
        t = Trade(variant, kind, s.side, s.i, s.t, s.entry, s.stop, target, round(risk, 2), s.line, s.text)
        done = exit_of(bars, s.i + 1, s.side, s.stop, target, flat_at, step)
        if done:
            j, px, why = done
            t.exit_i, t.exit_t, t.exit, t.why = j, int(bars[j].t.timestamp()), round(px, 2), why
            t.spy_pnl = round((px - s.entry) if s.side == "long" else (s.entry - px), 2)
            free_from = j + 1
        else:
            free_from = len(bars)
        out.append(t)
    return out


# ---------- Strategy C: the Charts tab's break and retest ----------

def run_c(bars: list[Bar], p: Params, last_entry: time, flat_at: time, source: str = "keeper", kind: str = "C",
          step: int = 1) -> tuple[list[dict], list[dict], list[Signal], list[Trade]]:
    """The method the Charts tab supports, from the YouTube video "Give Me 33 Minutes and You'll Never Place a Dumb
    Trade Again", on the Charts tab's own code:
    - lines: the 1-minute line keeper's (linekeeper.current_lines, with its keep / redraw / used-first-point rules),
      minute by minute, from the candles closed by then;
    - entry: the chart's Break and Retest tracker (trendlines.track): a close through a line, then a later candle that
      comes back to it (its wick within 0.1 ATR) and closes still on the broken side, "Retest held": buy a call after a
      break up (a put after a break down) at that candle's close;
    - exit: the position guard's rule (guard.py): a 1-minute close through the nearest line on the trade's side (a
      rising keeper line under price for a call, a falling one over it for a put), or back through the line it broke,
      whichever is nearer; it trails as new lines are drawn. No target: it rides the trend, closed at flat_at at the latest.
    The keeper runs here on the regular session's candles (the live keeper also sees the pre-market's).
    `source="auto"` (Tori Trades, kind "T"): the same entry and exit on the Charts tab's Auto trend lines instead
    (trendlines.auto_lines: through 3 or more swing points, 3 candles each side, that no wick goes past, within 0.15
    ATR; the 3 with the most touches each side), worked out again each time a new swing point is known, on the last
    AUTO_WINDOW minutes. That's the video's own drawing rule: as many touches as possible, nothing poking through.
    Returns the lines (each version), the Break/Retest marks, the signals and the trades."""
    from .linekeeper import KEEP, MAX_AGE, _closed_through, _drawing, current_lines, line_id
    from .trendlines import auto_lines, line_from_json, swings, track

    n = len(bars)
    ts = [int(b.t.timestamp()) for b in bars]
    idx = {t: k for k, t in enumerate(ts)}
    x = rth_minutes(bars)
    day = bars[-1].t.date() if bars else None
    kept: list[dict] = []  # the keeper's lines now, oldest first: {"d": drawing, "side": down|up, "rec": records index}
    recs: list[dict] = []
    marks: list[dict] = []
    signals: list[Signal] = []
    trades: list[Trade] = []
    used: dict[str, set[int]] = {"down": set(), "up": set()}
    seen: set[tuple[str, int, str]] = set()
    open_: dict | None = None
    exited = -1  # the candle the last trade closed on: no new one on that same close
    auto_seen = [-1]  # swing points known at the last Auto trend lines pass

    def side_name(s: str) -> str:
        return "resistance" if s == "down" else "support"

    def start(k: dict, i: int) -> None:
        d = k["d"]
        recs.append({"id": len(recs) + 1, "key": d["id"], "side": side_name(k["side"]), "basis": "wick",
                     "t1": d["t1"], "p1": d["p1"], "t2": d["t2"], "p2": d["p2"],
                     "i1": idx.get(d["t1"]), "i2": idx.get(d["t2"]),
                     "slope": round((d["p2"] - d["p1"]) / max(1e-9, x[idx[d["t2"]]] - x[idx[d["t1"]]]), 6),
                     "touches": [[d["t1"], ts[i]], [d["t2"], ts[i]]], "born": ts[i], "end": None, "why": None,
                     "text": d["name"], "label": d["name"].split(" (")[-1].rstrip(")")})
        k["rec"] = len(recs) - 1

    def finish(k: dict, i: int, why: str) -> None:
        r = recs[k["rec"]]
        if r["end"] is None:
            r["end"], r["why"] = ts[i], why

    for i in range(n):
        b = bars[i]
        now_bars = bars[:i + 1]
        lines = {id(k): line_from_json(k["d"], ET) for k in kept}  # the lines as drawn after the last candle
        # the open trade: out on a close through its floor (the guard's EXIT), or at flat_at
        if open_:
            t, broke = open_["trade"], open_["broke"]
            long = t.side == "long"
            prev = bars[i - 1]
            floors = [broke]
            for k in kept:
                ln = lines[id(k)]
                d_ = k["d"]  # a call's floor rises (a put's ceiling falls), as the guard's _holds_for
                if k["side"] == ("up" if long else "down") and ((d_["p2"] >= d_["p1"]) if long else (d_["p2"] <= d_["p1"])):
                    q = ln.price_at(prev.t)
                    if q is not None and ((prev.c >= q) if long else (prev.c <= q)):
                        floors.append(ln)
            at = [q for q in (ln.price_at(b.t) for ln in floors) if q is not None]
            level = round(max(at) if long else min(at), 2) if at else None  # the price shown is the one used
            if level is not None:
                t.trail.append([ts[i], level])
            why = None
            if level is not None and ((b.c < level) if long else (b.c > level)):
                why = "line"
            elif (b.t + timedelta(minutes=step)).time() >= flat_at:
                why = "time"
            if why:
                t.exit_i, t.exit_t, t.exit, t.why = i, ts[i], round(b.c, 2), why
                t.spy_pnl = round((b.c - t.entry) if long else (t.entry - b.c), 2)
                open_, exited = None, i
        # break and retest on each keeper line, as the chart's tracker sees it on the candles closed so far
        for k in kept:
            ln = lines[id(k)]
            here = ln.price_at(b.t)
            if here is None or not (b.l - 2 * (b.h - b.l) - 0.05 <= here <= b.h + 2 * (b.h - b.l) + 0.05):
                continue
            stages = track(ln, now_bars, 0.1)
            if not stages or stages[-1].index != i:
                continue
            s = stages[-1]
            key = (k["d"]["id"], s.index, s.stage)
            if key in seen:
                continue
            seen.add(key)
            name = {"broken": f"Break {'↑' if s.side == 'up' else '↓'}", "confirmed": "Retest held", "failed": "Retest failed"}[s.stage]
            marks.append({"t": ts[i], "stage": s.stage, "side": s.side, "line": recs[k["rec"]]["id"], "name": name, "text": s.text})
            if s.stage != "confirmed":
                continue
            long = s.side == "up"
            sig = Signal(i, ts[i], kind, "long" if long else "short", b.c, round(s.line, 2), recs[k["rec"]]["id"],
                         f"Break and retest on the {k['d']['name']}: {s.text}")
            signals.append(sig)
            if (open_ is None and exited != i and b.t.date() == day
                    and p.first_entry <= (b.t + timedelta(minutes=step)).time() <= last_entry):
                t = Trade(kind, kind, sig.side, i, ts[i], b.c, round(s.line, 2), None, round(abs(b.c - s.line), 2),
                          sig.line, sig.text, trail=[[ts[i], round(s.line, 2)]])
                trades.append(t)
                open_ = {"trade": t, "broke": ln}
        if source == "auto":  # the Charts tab's Auto trend lines, again each time a swing point becomes known
            found = len(sum(swings(now_bars, 3), []))
            if found != auto_seen[0]:
                auto_seen[0] = found
                lo = max(0, i + 1 - AUTO_WINDOW)
                got = auto_lines(bars[lo:i + 1], "rth", 3, 3, 0.15, 3)
                fresh = {}
                for a in got:
                    side = "down" if a.side == "resistance" else "up"
                    d = {"id": f"auto-{side[0]}{ts[lo + a.i1]:x}-{ts[lo + a.i2]:x}", "kind": "trend", "t1": ts[lo + a.i1],
                         "p1": round(a.p1, 2), "t2": ts[lo + a.i2], "p2": round(a.p2, 2), "clock": "rth", "extend": True,
                         "name": f"auto {'resistance' if side == 'down' else 'support'} line from "
                                 f"{bars[lo + a.i1].t:%H:%M} ({a.touches} touches)"}
                    fresh[d["id"]] = (d, side)
                for k in list(kept):
                    if k["d"]["id"] not in fresh:
                        finish(k, i, "replaced")
                        kept.remove(k)
                have = {k["d"]["id"] for k in kept}
                for did, (d, side) in fresh.items():
                    if did not in have:
                        k = {"d": d, "side": side}
                        start(k, i)
                        kept.append(k)
            continue
        # the keeper, as it runs a minute later on these candles
        for k in kept:
            if int(k["d"]["t1"]) not in used[k["side"]] and _closed_through(k["d"], k["side"], now_bars, ET):
                used[k["side"]].add(int(k["d"]["t1"]))
        fits = current_lines(now_bars, used, step, "rth")
        for side in ("down", "up"):
            fit = fits.get(side)
            if fit is None:
                continue
            fresh = _drawing(fit, "", ET, TF_LABEL.get(step, f"{step}m"), "rth")
            ours = [k for k in kept if k["side"] == side]
            active = ours[-1] if ours else None
            coords = lambda d: [int(d["t1"]), round(float(d["p1"]), 2), int(d["t2"]), round(float(d["p2"]), 2)]  # noqa: E731
            if active and active["d"]["t1"] == fresh["t1"] and not _closed_through(active["d"], side, now_bars, ET):
                if coords(active["d"]) != coords(fresh):  # redrawn through the new swing point
                    finish(active, i, "redrawn")
                    active["d"].update({x: fresh[x] for x in ("p1", "t2", "p2", "name")})
                    start(active, i)
                continue
            if active and coords(active["d"]) == coords(fresh):
                continue
            did = line_id(side, fresh["t1"], fresh["t2"], TF_LABEL.get(step, f"{step}m"))
            if any(k["d"]["id"] == did for k in kept):
                continue
            for k in ours:  # one never broken has no break on the chart to keep: the new line replaces it
                if k["d"]["t1"] == fresh["t1"] or not _closed_through(k["d"], side, now_bars, ET):
                    finish(k, i, "replaced")
                    kept.remove(k)
            fresh["id"] = did
            k = {"d": fresh, "side": side}
            start(k, i)
            kept.append(k)
        for side in ("down", "up"):  # the newest few each side, none older than 6 hours
            ours = [k for k in kept if k["side"] == side]
            for k in ours[:-KEEP] + [x for x in ours[-KEEP:] if ts[i] + 60 - x["d"]["t2"] > MAX_AGE.total_seconds()]:
                finish(k, i, "expired")
                kept.remove(k)
    for r in recs:
        r["p1"], r["p2"] = float(r["p1"]), float(r["p2"])
    return recs, marks, signals, trades


# ---------- options ----------

def option_symbol(day: date, right: str, strike: float) -> str:
    return f"SPY{day:%y%m%d}{right}{int(round(strike * 1000)):08d}"


def option_price(series: list[list], t: int, within: int = 180) -> float | None:
    """The option's last trade price at the close of the 1-minute candle starting at `t` (epoch): that candle's close,
    or the last one in the `within` seconds before. `series`: [[t, o, h, l, c, v], ...] oldest first."""
    best = None
    for row in series:
        if row[0] > t:
            break
        if t - row[0] <= within:
            best = row[4]
    return best


def option_at_exit(series: list[list], trade: Trade, spy: Bar | None) -> float | None:
    """The option's price when SPY reached the trade's exit inside the exit candle. Its close would be wrong: SPY can
    touch the stop and bounce back within the minute, and a stopped call would show a profit. So the exit level's place
    in SPY's high-low range that minute is put on the option's range that minute (a call moves with SPY, a put against
    it); an exit at SPY's open (a gap) is the option's open; the end-of-day exit is the option's close."""
    row = next((r for r in series if r[0] == trade.exit_t), None)
    if trade.why in ("time", "line") or spy is None or row is None:  # closes: priced at the close
        return option_price(series, trade.exit_t)
    _, oo, oh, ol, _, _ = row
    if trade.exit == round(spy.o, 2):
        return oo
    frac = 0.5 if spy.h <= spy.l else min(1.0, max(0.0, (trade.exit - spy.l) / (spy.h - spy.l)))
    return ol + frac * (oh - ol) if trade.side == "long" else oh - frac * (oh - ol)


def price_trade(trade: Trade, day: date, chains: dict[str, list[list]], spy_exit: Bar | None = None) -> None:
    """The trade's 0DTE contract at the strike nearest its entry (the next one if that one never traded), bought at its
    price at the entry candle's close and sold when SPY reached the exit (option_at_exit), a cent worse each way.
    `spy_exit`: SPY's exit candle."""
    right = "C" if trade.side == "long" else "P"
    base = round(trade.entry)
    for strike in (base, base + (1 if trade.entry >= base else -1)):
        sym = option_symbol(day, right, strike)
        series = chains.get(sym) or []
        entry = option_price(series, trade.entry_t)
        if entry is None:
            continue
        exit_ = option_at_exit(series, trade, spy_exit) if trade.exit_t else None
        o = {"symbol": sym, "strike": strike, "right": right, "entry": round(entry + COST, 2),
             "exit": round(max(exit_ - COST, 0.0), 2) if exit_ is not None else None}
        o["pnl"] = round(100 * (o["exit"] - o["entry"]), 2) if o["exit"] is not None else None
        trade.option = o
        return


def wanted_options(day: date, trades: list[Trade]) -> set[str]:
    out = set()
    for t in trades:
        right, base = ("C" if t.side == "long" else "P"), round(t.entry)
        out |= {option_symbol(day, right, base), option_symbol(day, right, base + (1 if t.entry >= base else -1))}
    return out


# ---------- the page's view of a day ----------

def day_json(day: date, res: DayResult, live: bool = False, tf: str = "1m") -> dict:
    return {
        "date": day.isoformat(), "live": live, "source": SOURCE, "names": NAMES,
        "rules": {"first_entry": f"{res.first_entry:%H:%M}", "last_entry": f"{res.last_entry:%H:%M}", "flat_at": f"{res.flat_at:%H:%M}"},
        "bars": [[int(b.t.timestamp()), b.o, b.h, b.l, b.c, b.v] for b in res.bars],
        "x": [round(v, 2) for v in rth_minutes(res.bars)], "tf": tf,
        "stoch": [[None if v is None else round(v, 1), None if w is None else round(w, 1)] for v, w in zip(res.k, res.d)],
        "lines": [asdict(x) for x in res.lines],
        "signals": [asdict(s) for s in res.signals],
        "trades": {v: [asdict(t) for t in ts] for v, ts in res.trades.items()},
        "klines": res.klines, "kmarks": res.kmarks, "alines": res.alines, "amarks": res.amarks,
    }


def summarize(days: list[dict]) -> dict:
    """Per variant: trades, wins (option P&L above zero), win rate, option dollars, SPY points; and per day."""
    out = {}
    for v in VARIANTS:
        rows = [t for d in days for t in d["trades"][v] if t["why"]]
        priced = [t for t in rows if t["option"] and t["option"]["pnl"] is not None]
        wins = [t for t in priced if t["option"]["pnl"] > 0]
        dollars = [t["option"]["pnl"] for t in priced]
        equity, peak, dd = 0.0, 0.0, 0.0
        for x in dollars:
            equity += x
            peak = max(peak, equity)
            dd = min(dd, equity - peak)
        out[v] = {"name": NAMES[v], "trades": len(rows), "priced": len(priced), "wins": len(wins),
                  "win_rate": round(100 * len(wins) / len(priced), 1) if priced else None,
                  "dollars": round(sum(dollars), 2), "avg_win": round(sum(x for x in dollars if x > 0) / len(wins), 2) if wins else None,
                  "avg_loss": round(sum(x for x in dollars if x <= 0) / (len(priced) - len(wins)), 2) if len(priced) > len(wins) else None,
                  "max_drawdown": round(dd, 2), "spy_points": round(sum(t["spy_pnl"] for t in rows), 2),
                  "spy_wins": sum(1 for t in rows if t["spy_pnl"] > 0),
                  "stops": sum(1 for t in rows if t["why"] in ("stop", "line")), "targets": sum(1 for t in rows if t["why"] == "target"),
                  "timeouts": sum(1 for t in rows if t["why"] == "time")}
    per_day = [{"date": d["date"], **{v: round(sum((t["option"] or {}).get("pnl") or 0 for t in d["trades"][v] if t["why"]), 2)
                                      for v in VARIANTS},
                **{f"{v}_n": sum(1 for t in d["trades"][v] if t["why"]) for v in VARIANTS}} for d in days]
    return {"variants": out, "days": per_day}


# ---------- data (Alpaca, read-only) ----------

class Data:
    """SPY's 1-minute candles (the whole market, SIP) and 0DTE option candles for past days, cached in `folder`."""

    def __init__(self, key: str, secret: str, folder: Path):
        from alpaca.data.historical.option import OptionHistoricalDataClient
        from alpaca.trading.client import TradingClient

        from .market import AlpacaMarket

        self.stocks = AlpacaMarket(key, secret)
        self.options = OptionHistoricalDataClient(key, secret)
        self.trading = TradingClient(key, secret, paper=True)  # the calendar only
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def sessions(self, end: date, n: int) -> list[tuple[date, time]]:
        """The last `n` trading days up to `end`, with each one's close (13:00 on half days)."""
        from alpaca.trading.requests import GetCalendarRequest

        rows = self.trading.get_calendar(GetCalendarRequest(start=end - timedelta(days=n * 2 + 10), end=end))
        days = [(r.date, r.close.time() if isinstance(r.close, datetime) else r.close) for r in rows]
        return days[-n:]

    def _cache(self, day: date) -> Path:
        return self.folder / f"{day.isoformat()}.json"

    def _load(self, day: date) -> dict:
        try:
            return json.loads(self._cache(day).read_text())
        except (OSError, ValueError):
            return {}

    def _save(self, day: date, data: dict) -> None:
        tmp = self._cache(day).with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, self._cache(day))

    def spy(self, day: date, close: time) -> list[Bar]:
        data = self._load(day)
        if "spy" not in data:
            start = datetime.combine(day, time(9, 30), tzinfo=ET)
            got = self.stocks.bars("SPY", "1Min", start, datetime.combine(day, close, tzinfo=ET), "sip", ET)
            data["spy"] = [[int(b.t.timestamp()), b.o, b.h, b.l, b.c, b.v] for b in got]
            self._save(day, data)
        return [Bar(datetime.fromtimestamp(r[0], ET), r[1], r[2], r[3], r[4], r[5]) for r in data["spy"]]

    def chains(self, day: date, close: time, symbols: set[str]) -> dict[str, list[list]]:
        from alpaca.data.requests import OptionBarsRequest
        from alpaca.data.timeframe import TimeFrame

        data = self._load(day)
        have = data.setdefault("options", {})
        need = sorted(s for s in symbols if s not in have)
        if need:
            start = datetime.combine(day, time(9, 30), tzinfo=ET)
            got = self.options.get_option_bars(OptionBarsRequest(symbol_or_symbols=need, timeframe=TimeFrame.Minute,
                                                                 start=start, end=datetime.combine(day, close, tzinfo=ET)))
            for s in need:
                have[s] = [[int(b.timestamp.timestamp()), b.open, b.high, b.low, b.close, b.volume] for b in got.data.get(s, [])]
            self._save(day, data)
        return {s: have.get(s, []) for s in symbols}


def to_step(bars: list[Bar], step: int) -> list[Bar]:
    """1-minute regular-hours candles as `step`-minute ones, each day counted from 9:30 (as the chart lines them up)."""
    if step == 1:
        return bars
    from .charting import resample_minutes

    return resample_minutes(bars, step, False)


def chains_to_step(chains: dict[str, list[list]], step: int) -> dict[str, list[list]]:
    """The option candles at the same size as SPY's, so a trade's price is the option's on the same candle."""
    if step == 1:
        return chains
    out = {}
    for sym, rows in chains.items():
        bars = [Bar(datetime.fromtimestamp(r[0], ET), r[1], r[2], r[3], r[4], r[5]) for r in rows]
        out[sym] = [[int(b.t.timestamp()), b.o, b.h, b.l, b.c, b.v] for b in to_step(bars, step)]
    return out


def day_file(day: date, tf: str) -> str:
    return f"{day.isoformat()}.json" if tf == "1m" else f"{day.isoformat()}-{tf}.json"


def backtest(data: Data, days: list[tuple[date, time]], out: Path, p: Params = Params(), say=print, tf: str = "1m",
             warm_days: list[tuple[date, time]] | None = None) -> dict:
    """Every day of `days`: the lines, signals and trades on `tf` candles (1m, 5m or 1h), each trade priced on its 0DTE
    option's candles of the same size. `warm_days`: the sessions before the first day, at least TFS[tf][1] of them, so
    the lines and indicators are already there on the first candle; trades are taken on the day itself only. Writes
    out/days/<date>[-tf].json and this timeframe's part of out/summary.json; returns that part."""
    step, warm = TFS[tf]
    (out / "days").mkdir(parents=True, exist_ok=True)
    every_day = (warm_days or []) + days
    done = []
    for n, (day, close) in enumerate(days):
        k = len(warm_days or []) + n
        span = every_day[max(0, k - warm):k + 1]
        raw = [b for d_, c_ in span for b in data.spy(d_, c_)]
        bars = to_step(raw, step)
        if len([b for b in bars if b.t.date() == day]) < (30 if step == 1 else 1):
            say(f"{day} {tf}: no candles, skipped")
            continue
        res = run_day(bars, p, close, step)
        every = [t for ts in res.trades.values() for t in ts]
        chains = chains_to_step(data.chains(day, close, wanted_options(day, every)), step) if every else {}
        for t in every:
            price_trade(t, day, chains, bars[t.exit_i] if t.exit_i is not None else None)
        d = day_json(day, res, tf=tf)
        (out / "days" / day_file(day, tf)).write_text(json.dumps(d))
        done.append(d)
        say(f"{day} {tf}: " + ", ".join(f"{v} {len(res.trades[v])} trades {sum((t.option or {}).get('pnl') or 0 for t in res.trades[v]):+.0f}$"
                                         for v in VARIANTS))
    part = summarize(done) | {"from": days[0][0].isoformat() if days else None, "to": days[-1][0].isoformat() if days else None,
                              "made": datetime.now(ET).isoformat(timespec="seconds"), "source": SOURCE, "tf": tf,
                              "params": {k: (v.isoformat() if isinstance(v, time) else v) for k, v in asdict(p).items()}}
    try:
        summary = json.loads((out / "summary.json").read_text())
    except (OSError, ValueError):
        summary = {}
    summary.setdefault("tfs", {})[tf] = part
    if tf == "1m":  # the top level stays the 1-minute backtest, as before
        summary.update({k: v for k, v in part.items()})
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    return part


def manual_price(data: "Data", day: date, close: time, tf: str, t: int, right: str, spy: float, kind: str,
                 level: float | None = None, strike: int | None = None) -> dict:
    """A trade you place yourself in the sim's Manual mode, on a past day: the 0DTE contract at the strike nearest SPY
    (or `strike`), priced as the strategies' trades are. Entry ("entry"): the option's close on the candle starting at
    `t`, a cent worse. Exit ("exit"): its close, a cent worse; or, with `level` (your stop or target, reached inside that
    candle), where SPY reached it (option_at_exit). Returns {symbol, strike, right, price} (price None in a data gap)."""
    step = TFS[tf][0]
    strike = int(strike if strike is not None else round(spy))
    sym = option_symbol(day, right, strike)
    series = chains_to_step(data.chains(day, close, {sym}), step).get(sym) or []
    if kind == "entry":
        px = option_price(series, t)
        return {"symbol": sym, "strike": strike, "right": right, "price": round(px + COST, 2) if px is not None else None}
    bar = next((b for b in to_step(data.spy(day, close), step) if int(b.t.timestamp()) == t), None)
    if level is None or bar is None:
        px = option_price(series, t)
    else:
        tr = Trade("M", "M", "long" if right == "C" else "short", 0, t, spy, level, None, 0.0, 0, "", exit_t=t,
                   exit=round(level, 2), why="stop")
        px = option_at_exit(series, tr, bar)
    return {"symbol": sym, "strike": strike, "right": right, "price": round(max(px - COST, 0.0), 2) if px is not None else None}


# ---------- live (paper only: simulated fills on the latest option quote) ----------

_live_lock = threading.Lock()


def regular_bars(bars: list[Bar], day: date, close: time, now: datetime) -> list[Bar]:
    """Today's regular-session candles that have closed by `now`."""
    return [b for b in bars if b.t.date() == day and time(9, 30) <= b.t.time() < close
            and b.t + timedelta(minutes=1) <= now]


def live_bars(minutes: list[Bar], close: time, now: datetime, tf: str) -> list[Bar]:
    """For the live sim on `tf` candles: the regular-hours 1-minute candles of today and the warm-up sessions before it
    (`minutes`: Market.minutes over enough sessions), as `tf` candles, the ones closed by `now` only. Empty before
    today's first candle."""
    step, warm = TFS[tf]
    today = now.date()
    days = sorted({b.t.date() for b in minutes if b.t.date() <= today})[-(warm + 1):]
    if not days or days[-1] != today:
        return []
    rth = [b for b in minutes if b.t.date() in days and time(9, 30) <= b.t.time() < (close if b.t.date() == today else time(16))
           and b.t + timedelta(minutes=1) <= now]
    return [b for b in to_step(rth, step) if b.t + timedelta(minutes=step) <= now]


def live_step(folder: Path, bars: list[Bar], now: datetime, close: time | None, quote, p: Params = Params(),
              tf: str = "1m") -> list[str]:
    """One pass during the session: trades are opened and closed as they happen and kept in folder/live-<date>.json,
    each at the option's quote at that moment (`quote(symbol)` -> (bid, ask) or None): bought at the ask, sold at the
    bid. Nothing is ordered anywhere. Returns what happened, in words."""
    if not bars:
        return []
    day = bars[-1].t.date()
    Path(folder).mkdir(parents=True, exist_ok=True)
    path = Path(folder) / live_file(day, tf)
    said: list[str] = []
    with _live_lock:
        try:
            state = json.loads(path.read_text())
        except (OSError, ValueError):
            state = {"date": day.isoformat(), "trades": {v: [] for v in VARIANTS}}
        step = TFS[tf][0]
        res = run_day(bars, p, close, step)
        _, flat_at = session_times(close, p)
        last = len(bars) - 1
        for v, (kind, reward) in VARIANTS.items():
            mine = state["trades"].setdefault(v, [])
            open_ = next((t for t in mine if not t.get("why")), None)
            if open_:
                start = next((i for i, b in enumerate(bars) if int(b.t.timestamp()) > open_["checked"]), len(bars))
                if kind in ("C", "T"):  # its exit is the lines' (the guard's rule), as worked out on today's candles so far
                    sim = next((t for t in res.trades[kind] if t.entry_t == open_["entry_t"]), None)
                    done = (sim.exit_i, sim.exit, sim.why) if sim and sim.exit_i is not None and sim.exit_i >= start else None
                    if sim:
                        open_["trail"] = sim.trail
                else:
                    done = exit_of(bars, start, open_["side"], open_["stop"], open_["target"], flat_at, step)
                open_["checked"] = int(bars[last].t.timestamp())
                if done:
                    j, px, why = done
                    q = quote(open_["option"]["symbol"]) if open_.get("option") else None
                    open_.update(exit_i=j, exit_t=int(bars[j].t.timestamp()), exit=round(px, 2), why=why,
                                 spy_pnl=round((px - open_["entry"]) if open_["side"] == "long" else (open_["entry"] - px), 2))
                    if open_.get("option"):
                        open_["option"]["exit"] = round(q[0], 2) if q else None
                        e, x_ = open_["option"]["entry"], open_["option"]["exit"]
                        open_["option"]["pnl"] = round(100 * (x_ - e), 2) if e is not None and x_ is not None else None
                    said.append(f"{NAMES[v]}: {why} at {px:.2f}")
                continue
            if kind in ("C", "T"):  # these enter as the day's simulation does (inside the entry hours, one at a time)
                sig = next((s for s in res.signals if s.kind == kind and s.i == last
                            and any(t.entry_i == last for t in res.trades[kind])), None)
            else:
                sig = next((s for s in res.signals if s.kind == kind and s.i == last), None)
            if not sig or any(t["entry_t"] == sig.t for t in mine):
                continue
            risk = abs(sig.entry - sig.stop)
            target = None if kind in ("C", "T") else round(sig.entry + reward * risk if sig.side == "long" else sig.entry - reward * risk, 2)
            right = "C" if sig.side == "long" else "P"
            sym = option_symbol(day, right, round(sig.entry))
            q = quote(sym)
            t = asdict(Trade(v, kind, sig.side, sig.i, sig.t, sig.entry, sig.stop, target, round(risk, 2), sig.line, sig.text))
            t["option"] = {"symbol": sym, "strike": round(sig.entry), "right": right, "entry": round(q[1], 2) if q else None,
                           "exit": None, "pnl": None}
            t["checked"] = sig.t
            mine.append(t)
            said.append(f"{NAMES[v]}: {sig.side} at {sig.entry:.2f}, stop {sig.stop:.2f}, "
                        f"{'no target (rides the lines)' if target is None else f'target {target:.2f}'}, {sym}")
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state))
        os.replace(tmp, path)
    return said


def live_file(day: date, tf: str) -> str:
    return f"live-{day.isoformat()}.json" if tf == "1m" else f"live-{day.isoformat()}-{tf}.json"


def live_view(folder: Path, bars: list[Bar], close: time | None, p: Params = Params(), tf: str = "1m") -> dict:
    """Today's chart for the page: the lines and signals from today's candles so far, and the trades as they were taken
    live (folder/live-<date>.json)."""
    if not bars:
        return {"date": None, "live": True, "bars": [], "lines": [], "signals": [], "trades": {v: [] for v in VARIANTS},
                "stoch": [], "names": NAMES, "source": SOURCE}
    day = bars[-1].t.date()
    res = run_day(bars, p, close, TFS[tf][0])
    out = day_json(day, res, live=True, tf=tf)
    try:
        state = json.loads((Path(folder) / live_file(day, tf)).read_text())
        out["trades"] = {v: state["trades"].get(v, []) for v in VARIANTS}
    except (OSError, ValueError):
        out["trades"] = {v: [] for v in VARIANTS}
    out["simulated"] = {v: [asdict(t) for t in ts] for v, ts in res.trades.items()}
    return out
