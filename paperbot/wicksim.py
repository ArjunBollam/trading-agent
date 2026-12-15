"""Lower-wick scalp, tested on past days (research only: nothing here can place an order).

The owner's idea (2026-12-14): when a 1-minute SPY candle makes a long lower wick at an extreme low, buy just above that
low and sell a little higher before the same candle closes.

A wick's low is only known to be the low after price has bounced off it, so the rule looks at each candle as it forms, at
the end of every second, and uses nothing later:
  - extreme: the candle's low so far is under the lowest low of the LOOKBACK closed candles before it;
  - JUST_ABOVE: the candle fell at least 0.5 ATR from its open to that low, and price is now 0.15 ATR or more above it;
  - WICK_FORMED: the lower wick so far is at least 0.5 ATR and at least twice the body;
  - at least MIN_LEFT seconds of the candle are left; one trade a candle.
It then buys one at-the-money call expiring that day, LATENCY seconds later, and sells at entry + target, or (with_stop)
when SPY trades under the low it bought above, or in the candle's last two seconds.

Prices are real option trades (OPRA, by Alpaca). Past bid and ask quotes aren't available, so two fills are worked out:
  - careful: buys at the highest trade of the entry second, sells at the target only once a trade prints a cent beyond it,
    and otherwise at the lowest trade of the exit second (what crossing the spread looks like);
  - best case: buys at the last trade seen, sells as soon as the target is touched. Real fills can't beat this.
No fees are taken off.

`python -m paperbot.wicksim --days 20` writes logs/wicksim/summary.json and trades.json; each day's SPY trades are cached
there as one open, high, low, close a second.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
LOOKBACK = 20  # closed candles whose lowest low this one must undercut
ATR_N = 14
MIN_LEFT = 10  # seconds of the candle left when it buys
LATENCY = 1  # seconds from seeing it to the order reaching the market
TARGETS = (0.01, 0.05, 0.10, 0.25, 0.50)  # dollars on the option; SPY options move in whole cents
RULES = ("JUST_ABOVE", "WICK_FORMED")
# trades that don't set a candle's low: odd lots, average-price, derivatively priced, out of sequence, extended hours...
NORMAL = {" ", "@", "F", "E", "X", "O", "5", "6"}
OPTION_NORMAL = {"I", "S"}  # electronic single-leg trades (not spreads, auctions or the floor)


@dataclass(frozen=True)
class Signal:
    sec: int  # second of the candle (0-59) at whose end it was seen
    low: float  # the candle's low so far
    last: float  # SPY then


@dataclass(frozen=True)
class Fill:
    entry: float
    exit: float
    why: str  # target | stop | time
    held: float  # seconds

    @property
    def pnl(self) -> float:
        return round((self.exit - self.entry) * 100, 2)


def find(seconds: list[tuple[int, float, float, float, float]], prior_low: float, atr: float, rule: str) -> Signal | None:
    """The first second of a forming candle the rule holds at. `seconds`: (second, open, high, low, close) in order."""
    if not seconds or atr <= 0:
        return None
    opened, low = seconds[0][1], float("inf")
    for sec, _, _, lo, last in seconds:
        low = min(low, lo)
        if 60 - (sec + 1) < MIN_LEFT:
            return None
        if low >= prior_low:
            continue
        if rule == "JUST_ABOVE":
            ok = opened - low >= 0.5 * atr and last - low >= 0.15 * atr
        else:
            wick, body = min(opened, last) - low, abs(last - opened)
            ok = wick >= 0.5 * atr and wick >= 2 * body
        if ok:
            return Signal(sec, low, last)
    return None


def stop_second(seconds: list[tuple[int, float, float, float, float]], sig: Signal) -> int | None:
    """The first second after the signal in which SPY traded under the low it bought above."""
    return next((s[0] for s in seconds if s[0] > sig.sec and s[3] < sig.low), None)


def fill(prints: list[tuple[float, float]], sig: Signal, target: float, stop: int | None, careful: bool) -> Fill | None:
    """One trade. `prints`: the option's (seconds into the candle, price), in order. None if nothing traded at entry."""
    start = sig.sec + 1 + LATENCY
    if careful:
        window = next((w for k in range(3) if (w := [p for t, p in prints if start + k <= t < start + k + 1])), None)
        if not window:
            return None
        bought = max(window)
        at = next(t for t, p in reversed(prints) if start <= t < start + 3 and p == bought)
    else:
        seen = [(t, p) for t, p in prints if t < start]
        if not seen:
            return None
        bought, at = seen[-1][1], float(start)
    goal = round(bought + target, 2)
    need = round(goal + 0.01, 2) if careful else goal
    out_at = None if stop is None else max(stop + 1 + LATENCY, at)
    for t, p in prints:
        if t <= at:
            continue
        if out_at is not None and t >= out_at:
            break
        if t >= 58:
            break
        if p >= need - 1e-9:
            return Fill(bought, goal, "target", round(t - at, 1))
    if out_at is not None and out_at < 58:
        rest, why = [p for t, p in prints if out_at <= t < out_at + 1], "stop"
        when = out_at
    else:
        rest, why, when = [p for t, p in prints if t >= 58], "time", 58.0
    if not rest:
        before = [p for t, p in prints if at < t < when]
        rest = before[-1:] or [bought]
    return Fill(bought, min(rest) if careful else rest[-1], why, round(when - at, 1))


def atrs(candles: list[tuple[float, float, float, float]]) -> list[float | None]:
    """The plain average true range of the last ATR_N candles, up to and including each one."""
    tr = [h - lo if i == 0 else max(h - lo, abs(h - candles[i - 1][3]), abs(lo - candles[i - 1][3]))
          for i, (_, h, lo, _) in enumerate(candles)]
    return [None if i + 1 < ATR_N else sum(tr[i + 1 - ATR_N:i + 1]) / ATR_N for i in range(len(tr))]


def occ(day: date, strike: int) -> str:
    return f"SPY{day:%y%m%d}C{strike * 1000:08d}"


class Ticks:
    """Real trades from Alpaca: SPY's (the whole market), kept as one candle a second, and options' around a signal."""

    def __init__(self, folder: Path):
        from alpaca.data.historical.option import OptionHistoricalDataClient
        from alpaca.data.historical.stock import StockHistoricalDataClient

        key, secret = os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"]
        self.stocks = StockHistoricalDataClient(key, secret, raw_data=True)
        self.options = OptionHistoricalDataClient(key, secret, raw_data=True)
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def day(self, day: date, close: time) -> list[list[float]]:
        """[[second of the session, open, high, low, close]...] from 9:30, for the seconds SPY traded in."""
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockTradesRequest

        path = self.folder / f"spy-{day.isoformat()}.json"
        if path.exists():
            return json.loads(path.read_text())
        start, end = datetime.combine(day, time(9, 30), tzinfo=ET), datetime.combine(day, close, tzinfo=ET)
        out: dict[int, list[float]] = {}
        t = start
        while t < end:
            upto = min(t + timedelta(minutes=15), end)
            got = self.stocks.get_stock_trades(StockTradesRequest(symbol_or_symbols="SPY", start=t, end=upto, feed=DataFeed.SIP))
            for x in sorted(got.get("SPY") or [], key=lambda x: x["t"]):
                if not set(x.get("c") or []) <= NORMAL:
                    continue
                k = int((_when(x["t"]) - start).total_seconds())
                if not 0 <= k < (end - start).total_seconds():
                    continue
                p = float(x["p"])
                if k in out:
                    b = out[k]
                    b[1], b[2], b[3] = max(b[1], p), min(b[2], p), p
                else:
                    out[k] = [p, p, p, p]
            t = upto
        rows = [[k, *v] for k, v in sorted(out.items())]
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows))
        tmp.replace(path)
        return rows

    def option(self, symbol: str, start: datetime) -> list[tuple[float, float]]:
        """The option's trades in the minute from `start`: (seconds into it, price)."""
        from alpaca.data.requests import OptionTradesRequest

        path = self.folder / "options" / f"{symbol}-{start:%H%M}.json"
        if path.exists():
            return [tuple(x) for x in json.loads(path.read_text())]
        got = self.options.get_option_trades(OptionTradesRequest(symbol_or_symbols=symbol, start=start, end=start + timedelta(minutes=1)))
        rows = []
        for x in sorted(got.get(symbol) or [], key=lambda x: x["t"]):
            c = x.get("c")
            if not set(c if isinstance(c, list) else [c]) <= OPTION_NORMAL:
                continue
            s = (_when(x["t"]) - start).total_seconds()
            if 0 <= s < 60:
                rows.append((round(s, 3), float(x["p"])))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows))
        return rows


def _when(text: str) -> datetime:
    """An Alpaca time, to the microsecond (they come with nanoseconds)."""
    body = text.rstrip("Z")
    head, _, frac = body.partition(".")
    return datetime.fromisoformat(f"{head}.{(frac + '000000')[:6]}+00:00")


def minutes(rows: list[list[float]]) -> dict[int, list[tuple[int, float, float, float, float]]]:
    """The session's seconds by the minute they are in: {minute: [(second of it, open, high, low, close)...]}."""
    out: dict[int, list] = {}
    for k, o, h, lo, c in rows:
        out.setdefault(int(k) // 60, []).append((int(k) % 60, o, h, lo, c))
    return out


def run_day(day: date, rows: list[list[float]], option) -> list[dict]:
    """Every signal of the day with its fills. `option(symbol, start)` gives an option's trades in a minute."""
    by = minutes(rows)
    keys = sorted(by)
    candles = [(by[m][0][1], max(s[2] for s in by[m]), min(s[3] for s in by[m]), by[m][-1][4]) for m in keys]
    atr = atrs(candles)
    out = []
    for i in range(LOOKBACK, len(keys)):
        if atr[i - 1] is None:
            continue
        prior = min(c[2] for c in candles[i - LOOKBACK:i])
        for rule in RULES:
            sig = find(by[keys[i]], prior, atr[i - 1], rule)
            if sig is None:
                continue
            start = datetime.combine(day, time(9, 30), tzinfo=ET) + timedelta(minutes=keys[i])
            symbol = occ(day, round(sig.last))
            prints = option(symbol, start)
            stop = stop_second(by[keys[i]], sig)
            enter = next((s[1] for s in by[keys[i]] if s[0] >= sig.sec + 1 + LATENCY), sig.last)
            row = {"day": day.isoformat(), "time": f"{start:%H:%M}", "rule": rule, "symbol": symbol, "signal": asdict(sig),
                   "atr": round(atr[i - 1], 4), "low_held": stop is None, "spy_after": round(candles[i][3] - enter, 4),
                   "candle": [round(x, 4) for x in candles[i]], "fills": {}}
            for careful in (True, False):
                for with_stop in (False, True):
                    for target in TARGETS:
                        f = fill(prints, sig, target, stop if with_stop else None, careful)
                        if f:
                            name = f"{'careful' if careful else 'best'}|{'stop' if with_stop else 'nostop'}|{target:.2f}"
                            row["fills"][name] = {**asdict(f), "pnl": f.pnl}
            out.append(row)
    return out


def summarise(trades: list[dict]) -> list[dict]:
    """One line per rule, fill, stop and target: trades, win rate, dollars a contract."""
    groups: dict[tuple, list[tuple[str, float, str]]] = {}
    for t in trades:
        for name, f in t["fills"].items():
            groups.setdefault((t["rule"], *name.split("|")), []).append((t["day"], f["pnl"], f["why"]))
    out = []
    for (rule, kind, stop, target), xs in sorted(groups.items()):
        pnl = [x[1] for x in xs]
        days: dict[str, float] = {}
        for d, p, _ in xs:
            days[d] = days.get(d, 0.0) + p
        sd = statistics.stdev(pnl) if len(pnl) > 1 else 0.0
        out.append({"rule": rule, "fills": kind, "stop": stop == "stop", "target": float(target), "trades": len(pnl),
                    "win_rate": round(100 * sum(p > 0 for p in pnl) / len(pnl), 1),
                    "hit_target": round(100 * sum(x[2] == "target" for x in xs) / len(xs), 1),
                    "total": round(sum(pnl), 2), "average": round(statistics.fmean(pnl), 2),
                    "t": round(statistics.fmean(pnl) / (sd / len(pnl) ** 0.5), 2) if sd else None,
                    "average_loss": round(statistics.fmean([p for p in pnl if p < 0]), 2) if any(p < 0 for p in pnl) else 0.0,
                    "worst": min(pnl), "green_days": sum(v > 0 for v in days.values()), "days": len(days)})
    return out


def main(argv: list[str] | None = None) -> None:
    from .config import load_dotenv
    from .tlsim import Data

    ap = argparse.ArgumentParser(description="backtest the lower-wick scalp on past days (places no orders)")
    ap.add_argument("--days", type=int, default=20)
    ap.add_argument("--end", default=None, help="last day, YYYY-MM-DD")
    ap.add_argument("--logs", default="logs")
    args = ap.parse_args(argv)
    load_dotenv(Path(".env"))
    folder = Path(args.logs) / "wicksim"
    ticks = Ticks(folder)
    end = date.fromisoformat(args.end) if args.end else datetime.now(ET).date()
    cal = Data(os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"], Path(args.logs) / "tlsim" / "cache")
    trades = []
    for day, close in cal.sessions(end, args.days):
        rows = ticks.day(day, close)
        got = run_day(day, rows, ticks.option)
        trades += got
        print(f"{day}: {len(rows):,} seconds with trades, signals "
              + ", ".join(f"{r} {sum(t['rule'] == r for t in got)}" for r in RULES), flush=True)
    (folder / "trades.json").write_text(json.dumps(trades))
    (folder / "summary.json").write_text(json.dumps(summarise(trades), indent=1))
    print(f"{len(trades)} signals; summary in {folder / 'summary.json'}")


if __name__ == "__main__":
    main()
