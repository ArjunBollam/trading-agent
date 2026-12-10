"""Candles and trades for the Charts tab and the alerts, from Alpaca, kept in memory so a chart can switch interval or
type without fetching again.

On the free data plan the whole market's (SIP) candles and trades are only available once they're 15 minutes old.
So a chart's candles come from the SIP up to 16 minutes ago, and the newest minutes from Robinhood's live candles
when it's connected, or IEX's (one exchange) when it isn't. On 2026-11-27 Robinhood's 1-minute closes were within a
cent of the tape's on 79% of SPY's regular-hours minutes (98% of NVDA's), IEX's on 33% (60%), and IEX had almost no
candles before or after hours. Those minutes' volume is that feed's share only. The response says from when."""

from __future__ import annotations

import threading
import time as clock
from datetime import date, datetime, time, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

from .charting import Print
from .features import Bar

SIP_DELAY = timedelta(minutes=16)
LIVE_SECONDS = 10  # Robinhood's live candles: a call takes 1 to 2 seconds, under the lock every chart and check waits on
# trade conditions that don't set the last price (average-price, out-of-sequence, corrected, official open/close...)
NOT_LAST_SALE = frozenset({"B", "C", "G", "H", "M", "N", "P", "Q", "R", "V", "W", "Z", "4", "7", "9"})


def _time(x) -> datetime:
    return x if isinstance(x, datetime) else datetime.fromisoformat(str(x).replace("Z", "+00:00"))


def _bars(rows, tz: ZoneInfo) -> list[Bar]:
    return [Bar(_time(r["t"]).astimezone(tz), float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"])) for r in rows]


def weekdays(end: date, n: int) -> list[date]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


class AlpacaMarket:
    """The raw calls: 1-minute and daily candles and trades, from the SIP or IEX."""

    def __init__(self, api_key: str, secret_key: str):
        from alpaca.data.historical.stock import StockHistoricalDataClient

        if not api_key or not secret_key:
            raise ValueError("ALPACA_API_KEY and ALPACA_SECRET_KEY must be set")
        self._client = StockHistoricalDataClient(api_key, secret_key, raw_data=True)

    def bars(self, symbol: str, timeframe: str, start: datetime, end: datetime, feed: str, tz: ZoneInfo) -> list[Bar]:
        from alpaca.data.enums import Adjustment, DataFeed
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame

        if start >= end:
            return []
        tf = TimeFrame.Minute if timeframe == "1Min" else TimeFrame.Day
        data = self._client.get_stock_bars(StockBarsRequest(symbol_or_symbols=symbol, timeframe=tf, start=start, end=end,
                                                            feed=DataFeed(feed), adjustment=Adjustment.SPLIT))
        return _bars(data.get(symbol, []) if isinstance(data, dict) else [], tz)

    def trades(self, symbol: str, start: datetime, end: datetime, feed: str) -> list[dict]:
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockTradesRequest

        if start >= end:
            return []
        data = self._client.get_stock_trades(StockTradesRequest(symbol_or_symbols=symbol, start=start, end=end, feed=DataFeed(feed)))
        return list(data.get(symbol, [])) if isinstance(data, dict) else []


class Market:
    """What the charts and alerts ask for, cached: finished sessions for good, today's for a few seconds."""

    def __init__(self, source, tz: ZoneInfo, now: Callable[[], datetime] | None = None, fresh_seconds: float = 4.0,
                 night_source=None):
        self.source, self.tz = source, tz
        self.night_source = night_source  # Robinhood's 24-hour market candles (read-only), for overnight charts and alerts
        self._night: dict[str, tuple[float, list[Bar]]] = {}
        self.now = now or (lambda: datetime.now(tz))
        self.fresh = fresh_seconds
        self._days: dict[tuple[str, date], list[Bar]] = {}  # finished sessions' 1-minute candles
        self._today: dict[str, tuple[float, list[Bar], datetime | None]] = {}  # (fetched at, candles, live feed from)
        self._feed: dict[str, str] = {}  # which live feed today's newest minutes came from: "Robinhood" or "IEX"
        self._daily: dict[str, tuple[float, list[Bar]]] = {}
        self._tapes: dict[tuple[str, date], tuple[list[Print], datetime | None, float]] = {}
        self._lock = threading.RLock()

    # ----- 1-minute candles -----

    def minutes(self, symbol: str, sessions: int = 1) -> tuple[list[Bar], datetime | None]:
        """1-minute candles (4:00 to 20:00) for the last `sessions` weekdays up to now, and the time from which they're
        the live feed's rather than the whole market's (None if none are; live_feed() says which feed)."""
        symbol = symbol.upper()
        now = self.now().astimezone(self.tz)
        days = weekdays(now.date(), max(sessions, 1) + 2 + sessions // 20)  # a holiday or two in between
        with self._lock:
            past = [d for d in days if d < now.date() and (symbol, d) not in self._days]
            if past:
                start = datetime.combine(past[0], time(0), tzinfo=self.tz)
                end = min(datetime.combine(past[-1] + timedelta(days=1), time(0), tzinfo=self.tz), now - SIP_DELAY)
                got = self.source.bars(symbol, "1Min", start, end, "sip", self.tz)
                for d in past:
                    if datetime.combine(d + timedelta(days=1), time(0), tzinfo=self.tz) <= now - SIP_DELAY:
                        self._days[(symbol, d)] = [b for b in got if b.t.date() == d]
                    else:  # yesterday evening, still inside the delay: keep it out of the cache for now
                        self._days.pop((symbol, d), None)
            out: list[Bar] = []
            for d in days:
                if d < now.date():
                    out += self._days.get((symbol, d), [])
            iex_from = None
            if days[-1] == now.date():
                today, iex_from = self._today_minutes(symbol, now)
                out += today
        # 4:00-20:00 only: since 2026-12-07 the SIP has the overnight market's candles too (20:00-4:00, about 260 a
        # night), which put 20:00 and 00:00 candles on the "Extended 4:00-20:00" chart and doubled Robinhood's own
        # overnight candles on 24-hour charts (around_the_clock). Overnight comes from Robinhood only.
        out = [b for b in out if whole_market_hours(b.t)]
        kept = sorted({b.t.date() for b in out})[-max(sessions, 1):]
        return ([b for b in out if b.t.date() >= kept[0]] if kept else []), iex_from

    def _today_minutes(self, symbol: str, now: datetime) -> tuple[list[Bar], datetime | None]:
        hit = self._today.get(symbol)
        if hit and clock.monotonic() - hit[0] < self.fresh and hit[1] and hit[1][-1].t.date() == now.date():
            return hit[1], hit[2]
        midnight = datetime.combine(now.date(), time(0), tzinfo=self.tz)
        cut = max(midnight, (now - SIP_DELAY).replace(second=0, microsecond=0))
        sip = self.source.bars(symbol, "1Min", midnight, cut, "sip", self.tz) if cut > midnight else []
        live, feed = self._live_minutes(symbol, now, cut)
        last = sip[-1].t if sip else None
        bars = sip + [b for b in live if last is None or b.t > last]
        live_from = next((b.t for b in bars if b.t >= cut), None) if live else None
        self._today[symbol] = (clock.monotonic(), bars, live_from)
        self._feed[symbol] = feed
        return bars, live_from

    def _live_minutes(self, symbol: str, now: datetime, cut: datetime) -> tuple[list[Bar], str]:
        """Today's minutes the whole market's candles aren't out for yet (from `cut`): Robinhood's live candles when it's
        connected and has fresh ones (they're far closer to the tape than IEX's, and IEX barely trades before or after
        hours), refreshed every LIVE_SECONDS; IEX's when Robinhood isn't connected, fails, or its newest candle is more
        than 5 minutes old."""
        if self.night_source is not None:
            try:
                live = [b for b in self.night(symbol, 1, 1, fresh=LIVE_SECONDS)
                        if b.t >= cut and b.t.date() == now.date() and time(4) <= b.t.time() < time(20)]
            except Exception:
                live = []
            if live and live[-1].t >= now - timedelta(minutes=5):
                return live, "Robinhood"
        return self.source.bars(symbol, "1Min", cut, now + timedelta(minutes=1), "iex", self.tz), "IEX"

    def live_feed(self, symbol: str) -> str:
        """Where today's newest minutes of `symbol` came from on the last fetch: "Robinhood" or "IEX"."""
        return self._feed.get(symbol.upper(), "IEX")

    # ----- daily candles -----

    def daily(self, symbol: str, years: float = 5) -> list[Bar]:
        """Split-adjusted daily candles, with today's from today's regular-hours minutes."""
        symbol = symbol.upper()
        now = self.now().astimezone(self.tz)
        with self._lock:
            hit = self._daily.get(symbol)
            if not hit or clock.monotonic() - hit[0] > 300:
                start = datetime.combine(now.date() - timedelta(days=int(365.25 * years) + 7), time(0), tzinfo=self.tz)
                rows = self.source.bars(symbol, "1Day", start, now - SIP_DELAY, "sip", self.tz)
                hit = (clock.monotonic(), [Bar(datetime.combine(b.t.date(), time(0), tzinfo=self.tz), b.o, b.h, b.l, b.c, b.v) for b in rows])
                self._daily[symbol] = hit
            out = [b for b in hit[1] if b.t.date() < now.date()]
        if now.weekday() < 5:
            minutes, _ = self.minutes(symbol, 1)
            rth = [b for b in minutes if b.t.date() == now.date() and time(9, 30) <= b.t.time() < time(16)]
            if rth:
                out.append(Bar(datetime.combine(now.date(), time(0), tzinfo=self.tz), rth[0].o, max(b.h for b in rth),
                               min(b.l for b in rth), rth[-1].c, sum(b.v for b in minutes if b.t.date() == now.date())))
        return out

    # ----- trades -----

    def prints(self, symbol: str, day: date) -> list[Print]:
        """IEX trades for one day, 4:00 to 20:00 (live on the free plan), topped up with only the new ones."""
        symbol = symbol.upper()
        now = self.now().astimezone(self.tz)
        start = datetime.combine(day, time(4, 0), tzinfo=self.tz)
        end = min(datetime.combine(day, time(20, 0), tzinfo=self.tz), now)
        with self._lock:
            got, last, at = self._tapes.get((symbol, day), ([], None, 0.0))
            if last is not None and (last >= end - timedelta(seconds=1) or clock.monotonic() - at < self.fresh):
                return got
            frm = start if last is None else last + timedelta(microseconds=1)
            while frm < end:
                stop = min(frm + timedelta(minutes=60), end)
                for r in self.source.trades(symbol, frm, stop, "iex"):
                    if NOT_LAST_SALE & set(r.get("c") or ()) or float(r.get("s") or 0) <= 0:
                        continue
                    got.append(Print(_time(r["t"]).astimezone(self.tz), float(r["p"]), float(r["s"])))
                frm = stop
            got.sort(key=lambda p: p.t)
            self._tapes[(symbol, day)] = (got, end, clock.monotonic())
            return got

    def night(self, symbol: str, sessions: int = 2, minutes: int = 5, fresh: float = 20) -> list[Bar]:
        """1- or 5-minute candles around the clock (Robinhood's 24-hour market: Sunday 20:00 to Friday 20:00), covering
        the last `sessions` days of trading time. Fetched again at most every `fresh` seconds, only the newest part."""
        from .trendlines import market_clock

        if self.night_source is None:
            raise ValueError("overnight candles come from Robinhood: set ROBINHOOD_MCP_URL and sign in with `paperbot robinhood-login`")
        symbol = symbol.upper()
        now = self.now().astimezone(self.tz)
        start = now
        while market_clock(now, "24h") - market_clock(start, "24h") < sessions * 86400 and now - start < timedelta(days=21):
            start -= timedelta(hours=1)
        with self._lock:
            hit = self._night.get((symbol, minutes))
            if hit and clock.monotonic() - hit[0] < fresh and hit[1] and hit[1][0].t <= start + timedelta(minutes=5):
                bars = hit[1]
            else:
                got: dict[datetime, Bar] = {b.t: b for b in (hit[1] if hit else [])}
                frm = start if not got or min(got) > start + timedelta(minutes=5) else max(got) - timedelta(minutes=30)
                while frm < now:
                    # a call's answer must stay under Robinhood's 1 MB: a week of 5-minute candles, 12 hours of 1-minute
                    stop = min(frm + (timedelta(days=7) if minutes == 5 else timedelta(hours=12)), now + timedelta(minutes=5))
                    for b in self.night_source.long_bars(symbol, minutes, frm, stop, "24_5"):
                        t = b.t.astimezone(self.tz)
                        got[t] = Bar(t, b.o, b.h, b.l, b.c, b.v)
                    frm = stop
                bars = [got[t] for t in sorted(got)]
                self._night[(symbol, minutes)] = (clock.monotonic(), bars)
        return [b for b in bars if b.t >= start - timedelta(minutes=5)]

    def last_price(self, symbol: str) -> tuple[float | None, float | None]:
        """(last price, the previous regular session's close)."""
        bars, _ = self.minutes(symbol, 2)
        if not bars:
            return None, None
        today = bars[-1].t.date()
        before = [b for b in bars if b.t.date() < today and time(9, 30) <= b.t.time() < time(16)]
        return bars[-1].c, (before[-1].c if before else None)


def whole_market_hours(t: datetime) -> bool:
    """4:00 to 20:00 on a weekday: when Alpaca has the whole market's candles (the tape, with IEX for the newest minutes)."""
    return t.weekday() < 5 and time(4) <= t.time() < time(20)


def around_the_clock(market, symbol: str, sessions: int, minutes: int, now: datetime) -> tuple[list[Bar], datetime | None]:
    """1- or 5-minute candles around the clock, with one rule for the charts, alerts, the position guard, the line keeper
    and the AI read: the whole market's candles (Alpaca, as the Extended chart shows them) from 4:00 to 20:00 on
    weekdays, and Robinhood's 24-hour market only outside them. Robinhood's own daytime candles can differ from the tape:
    SPY's 13:53 candle on 2026-11-27 closed at 727.92 there and at 728.18 on the tape, so a "With you" judged on one
    wasn't true of the other.

    Today, while the whole market trades, every daytime candle is the whole market's (none of Robinhood's in between or
    at the newest minute). On an earlier day Robinhood's fill in after the whole market's last candle (17:00 to 20:00
    on a half day) and before its first; a day the whole market has no candles for (a holiday) keeps Robinhood's.
    Returns the candles, oldest first, and when the whole market's IEX-only minutes start (None if none are in)."""
    from .charting import resample_minutes

    night = market.night(symbol, sessions, minutes)
    day, iex_from = market.minutes(symbol, sessions + 1)
    if not day:
        return night, None
    if minutes > 1:
        day = resample_minutes(day, minutes, True)
    step = timedelta(minutes=minutes)
    span: dict[date, tuple[datetime, datetime]] = {}
    for b in day:
        lo, hi = span.get(b.t.date(), (b.t, b.t))
        span[b.t.date()] = (min(lo, b.t), max(hi, b.t))
    here = now.astimezone(day[0].t.tzinfo)
    live = here.date() if whole_market_hours(here) else None

    def replaced(t: datetime) -> bool:
        s = span.get(t.date())
        if s is None or not whole_market_hours(t):
            return False
        end = datetime.combine(t.date(), time(20), tzinfo=t.tzinfo) if t.date() == live else s[1] + step
        return s[0] <= t < end

    start = night[0].t if night else day[0].t
    out = [b for b in night if not replaced(b.t)] + [b for b in day if b.t >= start]
    out.sort(key=lambda b: b.t)
    return out, (iex_from if iex_from and iex_from >= start else None)
