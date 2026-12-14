"""The AI research tab ("AI desk"): a separate tab beside Charts, Dashboard and Report, which it leaves as they are.

For a symbol and a mode (0DTE day trade, or swing up to one week) it gathers, with code only:
  - each timeframe's facts, levels and verdict (paperbot/htf.py) from closed candles: 1W, 1D, 4h, 1h, and for day
    trades 15m and 5m;
  - day-trade levels from today's session: VWAP, high and low of day so far;
  - the line keeper's and your own unbroken lines on those timeframes (logs/drawings.json, read only);
  - whether the bigger timeframes are against an up (call) or down (put) trade.
The trade-plan graph (paperbot/agents/plan_graph.py) then lets an AI choose a plan from these levels and facts, and code
checks it. Everything is information only: nothing here places an order anywhere.
"""

from __future__ import annotations

import json
import threading
import time as clock
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .charting import resample_minutes
from .features import Bar, regular
from .htf import FRAME_MINUTES, MODES, Level, against, as_dict, chart_series, closed, frames_for, read_frame, weekly
from .patterns import session_vwaps
from .trendlines import line_from_json

SESSIONS = 40  # sessions of 1-minute candles for the 1h and 4h charts: 80 four-hour candles, 280 one-hour ones
DAY_SESSIONS = 5  # for the 5m and 15m charts
DAILY_YEARS = 2
CACHE_SECONDS = 20
NEAR_DAY, NEAR_SWING = 1.0, 0.5  # see build(): how close a level in the way must be to count as a conflict
LINE_FRAMES = ("5m", "1h", "4h")  # timeframes the line keeper draws on (besides 1m, which day trades see through the guard)


def market_open(now: datetime) -> bool:
    """Regular hours on a weekday (NYSE holidays aren't known here)."""
    return now.weekday() < 5 and time(9, 30) <= now.time() < time(16)


def _intraday_levels(minutes: list[Bar], price: float) -> list[Level]:
    """The last session's VWAP and high and low so far (regular hours), as 5-minute day-trade levels."""
    days = sorted({b.t.date() for b in minutes if regular(b)})
    if not days:
        return []
    today = [b for b in minutes if b.t.date() == days[-1]]
    rth = [b for b in today if regular(b)]
    out: list[Level] = []
    vw = [v for v in session_vwaps(today) if v is not None]
    when = rth[-1].t.strftime("%b %-d %H:%M")
    if vw:
        out.append(Level("5m-VWAP", "5m", "vwap", vw[-1], f"VWAP {vw[-1]:.2f} (session of {days[-1]:%b %-d}, as of {when})",
                         rth[-1].t.timestamp()))
    hi, lo = max(rth, key=lambda b: b.h), min(rth, key=lambda b: b.l)
    out.append(Level("5m-HOD", "5m", "prior_high", hi.h, f"high of day {hi.h:.2f} ({hi.t:%b %-d %H:%M})", hi.t.timestamp()))
    out.append(Level("5m-LOD", "5m", "prior_low", lo.l, f"low of day {lo.l:.2f} ({lo.t:%b %-d %H:%M})", lo.t.timestamp()))
    return out


def _unbroken(drawings: list[dict], frames: tuple[str, ...], now: datetime):
    """(ID, timeframe, line, price now) for each unbroken line drawn on these timeframes, numbered per timeframe."""
    count: dict[str, int] = {}
    for d in drawings:
        tf = d.get("tf")
        if tf not in frames or tf not in LINE_FRAMES or d.get("broke") is not None:
            continue
        try:
            line = line_from_json(d, now.tzinfo)
        except ValueError:
            continue
        p = line.price_at(now)
        if p is None or p <= 0:
            continue
        count[tf] = count.get(tf, 0) + 1
        yield f"{tf}-LN{count[tf]}", tf, line, p


def _lines(drawings: list[dict], frames: tuple[str, ...], now: datetime) -> list[Level]:
    """Unbroken lines (the keeper's and yours) drawn on these timeframes, at their price now."""
    out: list[Level] = []
    for lid, tf, line, p in _unbroken(drawings, frames, now):
        name = line.name or line.label
        out.append(Level(lid, tf, "line", round(p, 2), f"{tf} line \"{name}\", at {p:.2f} now", line.t2.timestamp()))
    return out


def _line_paths(drawings: list[dict], tf: str, candles: list[dict], now: datetime) -> list[dict]:
    """The same lines as _lines, as drawn: their price at each shown candle where the line exists, under the same IDs."""
    out = []
    for lid, _, line, p in _unbroken(drawings, (tf,), now):
        pts = []
        for c in candles:
            v = line.price_at(datetime.fromtimestamp(c["t"], now.tzinfo))
            if v is not None and v > 0:
                pts.append({"t": c["t"], "v": round(v, 2)})
        if pts:
            out.append({"id": lid, "text": f"{tf} line \"{line.name or line.label}\", at {p:.2f} now", "points": pts})
    return out


def build(market, symbol: str, mode: str, now: datetime, scan_cfg=None, drawings: list[dict] | None = None,
          charts: bool = False) -> dict:
    """Everything the tab shows for one symbol and mode, worked out by code; with `charts`, also what each timeframe's
    chart draws (htf.chart_series, from the same candles)."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    symbol = symbol.upper()
    minutes, _ = market.minutes(symbol, SESSIONS)
    if not minutes:
        raise ValueError(f"no candles for {symbol}")
    price, price_t = minutes[-1].c, minutes[-1].t
    daily = market.daily(symbol, DAILY_YEARS)
    frames = frames_for(mode)
    recent_days = sorted({b.t.date() for b in minutes})[-DAY_SESSIONS:]
    reads, bars_by = {}, {}
    for tf in frames:
        if tf == "1D":
            bars = closed(daily, tf, now)
        elif tf == "1W":
            bars = closed(weekly(daily), tf, now)
        else:
            src = minutes if tf in ("1h", "4h") else [b for b in minutes if b.t.date() >= recent_days[0]]
            bars = closed(resample_minutes(src, FRAME_MINUTES[tf], False), tf, now)
        reads[tf] = read_frame(bars, tf, price, scan_cfg)
        bars_by[tf] = bars
    extra = (_intraday_levels(minutes, price) if mode == "day" else []) + _lines(drawings or [], frames, now)
    for lv in extra:  # into their timeframe's levels, so the alignment check sees them
        if lv.tf in reads:
            reads[lv.tf].levels.append(lv)
    m = MODES[mode]
    context = tuple(tf for tf in frames if tf in m["context"])
    # "near" for a level in the way: one 1-hour ATR for a day trade (about an hour's typical range), half a daily ATR
    # for a swing; a weekly level 6 points away matters to a swing, not to the next hour
    yard_tf, share = ("1h", NEAR_DAY) if mode == "day" else ("1D", NEAR_SWING)
    yard = reads.get(yard_tf).atr if reads.get(yard_tf) else None
    near = (share * yard, f"{share:g} of a {yard_tf} ATR") if yard else None
    alignment = {}
    for direction in ("up", "down"):
        a = against(reads, direction, price, context, near)
        a["room"] = against(reads, direction, price, frames)["room"]  # the nearest level ahead on any timeframe
        alignment[direction] = a
    trade_atr = next((reads[tf].atr for tf in m["trade"][::-1] if reads.get(tf) and reads[tf].atr), None)
    levels = sorted((lv for r in reads.values() for lv in r.levels), key=lambda lv: -lv.price)
    out = {
        "symbol": symbol, "mode": mode, "mode_label": m["label"], "at": now.timestamp(),
        "price": price, "price_t": price_t.timestamp(), "open": market_open(now),
        "trade_frames": list(m["trade"]), "context_frames": list(m["context"]), "frames": [as_dict(reads[tf]) for tf in frames],
        "levels": [lv.__dict__ for lv in levels], "facts": [f.__dict__ for r in reads.values() for f in r.facts],
        "alignment": alignment, "trade_atr": trade_atr,
    }
    if charts:
        out["charts"] = {}
        for tf in frames:
            ch = chart_series(bars_by[tf], tf, reads[tf])
            ch["lines"] = _line_paths(drawings or [], tf, ch["candles"], now)
            out["charts"][tf] = ch
    return out


class Desk:
    """The tab's files in logs/desk/: runs.jsonl (every plan run: inputs, the AI's answers, the checks), decisions.jsonl
    (Took it / Pass / expired), and a short cache of snapshots."""

    def __init__(self, log_dir: Path):
        self.folder = Path(log_dir) / "desk"
        self._cache: dict[tuple[str, str, bool], tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def snapshot(self, market, symbol: str, mode: str, now: datetime, scan_cfg=None, drawings=None,
                 fresh: bool = False, charts: bool = False) -> dict:
        key = (symbol.upper(), mode, charts)
        with self._lock:
            hit = self._cache.get(key)
        if hit and not fresh and clock.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
        snap = build(market, symbol, mode, now, scan_cfg, drawings, charts)
        with self._lock:
            self._cache[key] = (clock.monotonic(), snap)
        return snap

    def _append(self, name: str, row: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        with open(self.folder / name, "a") as f:
            f.write(json.dumps(row, default=str) + "\n")

    def record_run(self, row: dict) -> None:
        self._append("runs.jsonl", row)

    def record_decision(self, row: dict) -> None:
        self._append("decisions.jsonl", row)

    def _read(self, name: str, n: int) -> list[dict]:
        try:
            lines = (self.folder / name).read_text().splitlines()[-n:]
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    def runs(self, n: int = 20) -> list[dict]:
        return self._read("runs.jsonl", n)

    def decisions(self, n: int = 50) -> list[dict]:
        return self._read("decisions.jsonl", n)

    # ----- plans you took (Took it): the background watch (desk_watch.py) follows them -----

    def plans(self) -> list[dict]:
        try:
            data = json.loads((self.folder / "plans.json").read_text())
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def save_plans(self, plans: list[dict]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / "plans.json.tmp"
        tmp.write_text(json.dumps(plans[-50:], indent=1))
        tmp.replace(self.folder / "plans.json")

    def add_plan(self, plan: dict) -> None:
        self.save_plans([p for p in self.plans() if p.get("id") != plan.get("id")] + [plan])


def positions(log_dir: Path) -> list[dict]:
    """Your Robinhood positions as the position guard last saw them (logs/guard.json): symbol, what it is, and its
    direction (calls and shares are up, puts down)."""
    try:
        g = json.loads((Path(log_dir) / "guard.json").read_text())
    except (OSError, ValueError):
        return []
    out = []
    for p in g.get("positions") or []:
        if p.get("symbol") and p.get("bullish") is not None:
            out.append({"symbol": p["symbol"], "position": p.get("position") or p["symbol"],
                        "direction": "up" if p["bullish"] else "down", "expires_today": bool(p.get("expires_today"))})
    return out


def time_limit_end(mode: str, amount: int, now: datetime) -> datetime:
    """When a plan's time limit runs out: day trades in minutes, never past today's 16:00 close; swings in trading days
    (weekends skipped), at that day's close."""
    if mode == "day":
        start = now if market_open(now) else datetime.combine(_next_session(now), time(9, 30), tzinfo=now.tzinfo)
        return min(start + timedelta(minutes=amount), datetime.combine(start.date(), time(16), tzinfo=now.tzinfo))
    d = now.date() if now.time() < time(16) and now.weekday() < 5 else _next_session(now)
    left = max(amount, 1) - 1
    while left:
        d += timedelta(days=1)
        if d.weekday() < 5:
            left -= 1
    return datetime.combine(d, time(16), tzinfo=now.tzinfo)


def _next_session(now: datetime) -> date:
    d = now.date() + timedelta(days=1) if now.time() >= time(16) or now.weekday() >= 5 else now.date()
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d
