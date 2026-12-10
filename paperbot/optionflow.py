"""Options volume for the Charts tab: how many call and put contracts traded in each candle, and the big option trades
(like the $328,944 sweep of NVDA $145 calls at 09:47:41 on 2026-12-08), on the candle each happened in.

Data: Alpaca's historical option candles and trades (the trade reports of the U.S. options tape, OPRA, as Alpaca's free
plan serves them; the NVDA sweep came out exactly as TrendSpider reported it). Contracts: the symbol's listed calls and
puts expiring from that day to 10 days after it, strikes within 12% of the day's first price (expired ones included).

- Volume per candle: the sum of those contracts' 1-minute volume in the candle's minutes.
- Big trades: prints of one contract that follow each other within 50 ms are one order; one filled on 3 or more
  exchanges at once is a sweep (an order taking every contract offered at its price, across the market: what flow
  services flag). Sweeps of $250,000 or more in premium (contracts x price x 100), the 30 biggest each day. (A plain
  "biggest 20 orders" left out the NVDA sweep: that day had 192 orders of $100K+, many of them big put blocks.)
  The tape doesn't say who traded or whether they bought or sold, so the labels don't either.

Reading a day's trades takes a while (SPY: ~3,000 busy contract-minutes, about 2 minutes), so it's done in the
background: the chart shows what's ready and fills in as it reloads. Finished days are saved in logs/optionflow/ and
never read again.

Nothing here is alerted or traded on: it's for looking at on the chart."""

from __future__ import annotations

import json
import os
import threading
import time
from bisect import bisect_right
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

EXPIRY_DAYS = 10  # contracts expiring up to this many calendar days after the day
STRIKES = 0.12  # strikes within this fraction of the day's first price
MIN_PREMIUM = 250_000.0  # a sweep this big (in dollars of premium) is a big trade
TOP = 30  # big trades shown each day, the biggest
GAP_MS = 50  # prints of one contract this close together are one order
SWEEP_EXCHANGES = 3  # an order filled on this many exchanges or more is a sweep
SESSIONS = 3  # the chart's last sessions that get options volume
OPEN_T, CLOSE_T = (9, 30), (16, 15)  # option trading hours, ET (index and ETF options trade to 16:15)
TODAY_SECONDS = 60  # today's numbers are fetched again after this long


@dataclass(frozen=True)
class Contract:
    symbol: str
    expiry: date
    strike: float
    call: bool


@dataclass(frozen=True)
class Print:
    t: datetime
    size: float
    price: float
    exchange: str


@dataclass(frozen=True)
class BigTrade:
    t: datetime  # its first print
    contract: Contract
    contracts: float
    premium: float  # dollars: each print's size x price x 100
    prints: int
    exchanges: int
    span_ms: int
    low: float
    high: float

    @property
    def sweep(self) -> bool:
        return self.exchanges >= SWEEP_EXCHANGES

    def label(self) -> str:
        p = self.premium
        money = f"${p / 1e6:.1f}M" if p >= 1e6 else f"${p / 1e3:.0f}K"
        return f"{'Calls' if self.contract.call else 'Puts'} {money}{' sweep' if self.sweep else ''}"

    def text(self, tz: ZoneInfo) -> str:
        c = self.contract
        price = f"${self.low:g}" if self.low == self.high else f"${self.low:g} to ${self.high:g}"
        where = f"{self.prints} print{'s' if self.prints != 1 else ''} on {self.exchanges} exchange{'s' if self.exchanges != 1 else ''}"
        return (f"{self.t.astimezone(tz):%H:%M:%S}: {self.contracts:,.0f} {c.expiry:%b} {c.expiry.day} ${c.strike:g} "
                f"{'call' if c.call else 'put'}s at {price}, ${self.premium:,.0f}, {where} in {self.span_ms} ms"
                f"{' (a sweep)' if self.sweep else ''}. The tape doesn't say who traded or whether it was bought or sold.")


class Source(Protocol):
    def contracts(self, underlying: str, exp_gte: date, exp_lte: date, strike_gte: float, strike_lte: float) -> list[Contract]: ...
    def minutes(self, symbols: list[str], start: datetime, end: datetime) -> dict[str, list[tuple[datetime, float, float]]]: ...
    def prints(self, symbols: list[str], start: datetime, end: datetime) -> dict[str, list[Print]]: ...


class AlpacaOptions:
    """Alpaca's option contracts (paper trading API: listings only), 1-minute option candles and trades."""

    def __init__(self, api_key: str, secret_key: str):
        from alpaca.data.historical.option import OptionHistoricalDataClient
        from alpaca.trading.client import TradingClient

        self._trading = TradingClient(api_key, secret_key, paper=True)
        self._data = OptionHistoricalDataClient(api_key, secret_key)

    def contracts(self, underlying, exp_gte, exp_lte, strike_gte, strike_lte):
        from alpaca.trading.enums import AssetStatus
        from alpaca.trading.requests import GetOptionContractsRequest

        out = []
        for status in (AssetStatus.ACTIVE, AssetStatus.INACTIVE):  # inactive: expired ones, for past days
            token = None
            while True:
                r = self._trading.get_option_contracts(GetOptionContractsRequest(
                    underlying_symbols=[underlying], status=status, expiration_date_gte=exp_gte, expiration_date_lte=exp_lte,
                    strike_price_gte=str(round(strike_gte, 2)), strike_price_lte=str(round(strike_lte, 2)), limit=1000,
                    page_token=token))
                for c in r.option_contracts or []:
                    kind = getattr(c.type, "value", c.type)
                    out.append(Contract(c.symbol, c.expiration_date, float(c.strike_price), kind == "call"))
                token = r.next_page_token
                if not token:
                    break
        return list({c.symbol: c for c in out}.values())

    def minutes(self, symbols, start, end):
        from alpaca.data.requests import OptionBarsRequest
        from alpaca.data.timeframe import TimeFrame

        out: dict[str, list[tuple[datetime, float, float]]] = {}
        for i in range(0, len(symbols), 100):
            got = self._data.get_option_bars(OptionBarsRequest(symbol_or_symbols=symbols[i:i + 100], timeframe=TimeFrame.Minute,
                                                               start=start, end=end)).data
            for s, rows in got.items():
                out[s] = [(b.timestamp, float(b.volume), float(b.vwap or b.close)) for b in rows]
        return out

    def prints(self, symbols, start, end):
        from alpaca.data.requests import OptionTradesRequest

        got = self._data.get_option_trades(OptionTradesRequest(symbol_or_symbols=symbols, start=start, end=end)).data
        return {s: [Print(t.timestamp, float(t.size), float(t.price), str(t.exchange)) for t in rows] for s, rows in got.items()}


def orders(contract: Contract, prints: list[Print]) -> list[BigTrade]:
    """A contract's prints grouped into orders: each print within GAP_MS of the one before it."""
    out: list[BigTrade] = []
    group: list[Print] = []

    def close() -> None:
        if group:
            out.append(BigTrade(group[0].t, contract, sum(p.size for p in group), sum(p.size * p.price * 100 for p in group),
                                len(group), len({p.exchange for p in group}),
                                round((group[-1].t - group[0].t).total_seconds() * 1000), min(p.price for p in group),
                                max(p.price for p in group)))

    for p in sorted(prints, key=lambda p: p.t):
        if group and (p.t - group[-1].t).total_seconds() * 1000 > GAP_MS:
            close()
            group = []
        group.append(p)
    close()
    return out


@dataclass
class Day:
    """One underlying's options on one day: volume per minute and its big trades."""

    contracts: dict[str, Contract] = field(default_factory=dict)
    volume: dict[datetime, list[float]] = field(default_factory=dict)  # minute -> [call contracts, put contracts]
    premium: dict[tuple[str, datetime], float] = field(default_factory=dict)  # (contract, minute) -> dollars
    looked: set = field(default_factory=set)  # contract-minutes already read print by print
    trades: list[BigTrade] = field(default_factory=list)  # sweeps of MIN_PREMIUM or more, biggest first
    newest: datetime | None = None  # the newest option candle's minute
    fetched: float = 0.0  # time.monotonic() of the last fetch
    done: bool = False  # a finished day: never fetched again
    busy: bool = False  # being fetched now (in the background)
    todo: int = 0  # contract-minutes still to read for big trades
    error: str | None = None


def _save(path: Path, day: Day) -> None:
    data = {"volume": {m.isoformat(): v for m, v in day.volume.items()}, "newest": day.newest.isoformat() if day.newest else None,
            "trades": [{**asdict(o), "t": o.t.isoformat(), "contract": {**asdict(o.contract), "expiry": o.contract.expiry.isoformat()}}
                       for o in day.trades]}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


def _load(path: Path) -> Day | None:
    try:
        data = json.loads(path.read_text())
        trades = []
        for o in data["trades"]:
            c = o["contract"]
            trades.append(BigTrade(**{**o, "t": datetime.fromisoformat(o["t"]),
                                      "contract": Contract(c["symbol"], date.fromisoformat(c["expiry"]), c["strike"], c["call"])}))
        return Day(volume={datetime.fromisoformat(m): v for m, v in data["volume"].items()}, trades=trades,
                   newest=datetime.fromisoformat(data["newest"]) if data["newest"] else None, done=True)
    except (OSError, ValueError, KeyError, TypeError):
        return None


class Flow:
    """Options volume and big trades per (underlying, day): fetched in the background (or at once, `background=False`),
    kept in memory (the last 60 days asked for), and finished days saved in `folder`."""

    def __init__(self, source: Source, tz: ZoneInfo, folder: Path | None = None, clock=time.monotonic, background: bool = True):
        self.source, self.tz, self.folder, self.clock, self.background = source, tz, folder, clock, background
        self.days: dict[tuple[str, date], Day] = {}
        self.lock = threading.Lock()
        self.slots = threading.Semaphore(2)  # at most two days fetched at once

    def _path(self, underlying: str, d: date) -> Path | None:
        return self.folder / f"{underlying}_{d.isoformat()}.json" if self.folder else None

    def day(self, underlying: str, d: date, first_price: float, now: datetime) -> Day:
        """The day as far as it's known; starts (or, without background, does) the next fetch when one is due."""
        with self.lock:
            key = (underlying, d)
            day = self.days.get(key)
            if day is None:
                path = self._path(underlying, d)
                day = (_load(path) if path and path.exists() else None) or Day()
                self.days[key] = day
                while len(self.days) > 60:
                    self.days.pop(next(iter(self.days)))
            due = not day.done and not day.busy and (not day.fetched or self.clock() - day.fetched >= TODAY_SECONDS)
            if due:
                day.busy = True
        if due:
            job = lambda: self._run(underlying, d, first_price, now, day)  # noqa: E731
            if self.background:
                threading.Thread(target=job, name=f"optionflow {underlying} {d}", daemon=True).start()
            else:
                job()
        return day

    def _run(self, underlying: str, d: date, first_price: float, now: datetime, day: Day) -> None:
        with self.slots:
            try:
                if not day.contracts:
                    cs = self.source.contracts(underlying, d, d + timedelta(days=EXPIRY_DAYS), first_price * (1 - STRIKES),
                                               first_price * (1 + STRIKES))
                    day.contracts = {c.symbol: c for c in cs}
                self._fetch(day, d, now)
                day.error = None
                path = self._path(underlying, d)
                if day.done and path:
                    _save(path, day)
            except Exception as e:  # the data source: keys, network, rate limits; tried again a minute later
                day.error = f"{type(e).__name__}: {e}"
                day.done = False
            finally:
                day.fetched, day.busy = self.clock(), False

    def _fetch(self, day: Day, d: date, now: datetime) -> None:
        start = datetime(d.year, d.month, d.day, *OPEN_T, tzinfo=self.tz)
        end = datetime(d.year, d.month, d.day, *CLOSE_T, tzinfo=self.tz)
        finished = now >= end + timedelta(minutes=30)
        since = max(start, day.newest - timedelta(minutes=2)) if day.newest else start  # the last minutes may have grown
        if day.contracts:
            got = self.source.minutes(sorted(day.contracts), since, end if finished else min(end, now))
            volume = {m: v for m, v in day.volume.items() if m < since}
            newest = max((m for m in volume), default=None)
            for sym, rows in got.items():
                c = day.contracts.get(sym)
                if c is None:
                    continue
                for t, vol, vwap in rows:
                    m = t.astimezone(self.tz).replace(second=0, microsecond=0)
                    if not start <= m < end:
                        continue
                    volume.setdefault(m, [0.0, 0.0])[0 if c.call else 1] += vol
                    day.premium[(sym, m)] = vol * vwap * 100
                    newest = max(newest, m) if newest else m
            day.volume, day.newest = volume, newest  # swapped in whole: a chart reading it meanwhile sees one or the other
            self._big(day)
        day.done = finished

    def _big(self, day: Day) -> None:
        """Big trades: every contract-minute with MIN_PREMIUM or more traded, read print by print, busiest minutes
        first (the newest minute again next time, as it may have grown)."""
        todo = sorted(((p, k) for k, p in day.premium.items() if p >= MIN_PREMIUM and k not in day.looked), reverse=True)
        by_minute: dict[datetime, list[str]] = {}
        for _, (sym, m) in todo:
            by_minute.setdefault(m, []).append(sym)
        day.todo = sum(len(v) for v in by_minute.values())
        for m, syms in by_minute.items():
            # a second either side, so an order that crosses into the next or last minute is read whole
            got = self.source.prints(syms, m - timedelta(seconds=1), m + timedelta(minutes=1, seconds=1))
            found = []
            for sym in syms:
                if m != day.newest:
                    day.looked.add((sym, m))
                for o in orders(day.contracts[sym], got.get(sym, [])):
                    # a sweep starting in this minute (one starting in the second before belongs to the last minute)
                    if o.sweep and o.premium >= MIN_PREMIUM and o.t.astimezone(self.tz).replace(second=0, microsecond=0) == m:
                        found.append(o)
            day.trades = sorted({(o.contract.symbol, o.t): o for o in day.trades + found}.values(), key=lambda o: -o.premium)
            day.todo -= len(syms)


_FLOW: dict[str, Flow] = {}


def flow_for(tz: ZoneInfo, folder: Path | None = None) -> Flow:
    """The process's Flow on Alpaca (keys from the environment)."""
    if "alpaca" not in _FLOW:
        key, secret = os.environ.get("ALPACA_API_KEY", ""), os.environ.get("ALPACA_SECRET_KEY", "")
        if not key or not secret:
            raise ValueError("ALPACA_API_KEY and ALPACA_SECRET_KEY must be set")
        _FLOW["alpaca"] = Flow(AlpacaOptions(key, secret), tz, folder)
    return _FLOW["alpaca"]


def for_chart(flow: Flow, symbol: str, starts: list[datetime], seconds: int, firsts: dict[date, float], now: datetime,
              tz: ZoneInfo) -> dict:
    """The chart's options volume pane (one value per candle) and big-trade labels, from candle start times `starts`
    (each `seconds` long). Candles get the minutes inside them only; a big trade goes on the candle it happened in,
    or nowhere."""
    days = sorted({t.date() for t in starts if t.date() in firsts and t.weekday() < 5})[-SESSIONS:]
    calls: list[float | None] = [None] * len(starts)
    puts: list[float | None] = [None] * len(starts)
    span = timedelta(seconds=seconds)

    def candle(t: datetime) -> int | None:
        k = bisect_right(starts, t) - 1
        return k if k >= 0 and starts[k] <= t < starts[k] + span else None

    labels, newest, loading, errors = [], None, [], []
    for d in days:
        day = flow.day(symbol, d, firsts[d], now)
        if day.error:
            errors.append(f"{d:%b} {d.day}: {day.error}")
        if day.busy or (day.todo and not day.done):
            loading.append(f"{d:%b} {d.day}" + (f" ({day.todo} busy contract-minutes to read)" if day.todo else ""))
        vol, day_newest, trades = day.volume, day.newest, day.trades
        for m, (cv, pv) in vol.items():
            k = candle(m)
            if k is None:
                continue
            calls[k] = (calls[k] or 0.0) + cv
            puts[k] = (puts[k] or 0.0) - pv  # drawn below zero
        for o in trades[:TOP]:
            k = candle(o.t.astimezone(tz))
            if k is not None:
                labels.append({"k": k, "call": o.contract.call, "name": o.label(), "text": o.text(tz), "premium": round(o.premium)})
        if day_newest:
            newest = max(newest, day_newest) if newest else day_newest
            # candles in that day's option hours, up to its newest option minute, with no volume: 0, not blank
            opens = datetime(d.year, d.month, d.day, *OPEN_T, tzinfo=tz)
            for k, t in enumerate(starts):
                if calls[k] is None and opens <= t.astimezone(tz) <= day_newest:
                    calls[k], puts[k] = 0.0, 0.0
    return {"calls": calls, "puts": puts, "labels": labels, "days": [d.isoformat() for d in days],
            "newest": int(newest.timestamp()) if newest else None, "loading": loading, "errors": errors}
