"""Insider sells and buys from SEC Form 4 filings, for the Insider sells tab.

Every Form 4 filed on a day is listed with EDGAR full-text search (efts.sec.gov indexes each filing's XML) and read from
the EDGAR archive. Only lines in a filing's table of shares (not options) with code S (a sale) or P (a purchase) count as
sells and buys. Awards (A), option exercises (M), shares withheld for tax (F), gifts (G) and the rest are counted apart:
they aren't trades in the market. Amended filings (4/A) restate earlier ones and aren't counted.

The filing's price is what the insider typed. Each line's price is checked against that day's candle (Alpaca, low to
high, 1% either way for trades outside 9:30-16:00). The totals are of checked lines only; the rest are listed and marked.
The filing doesn't say whether the insider thinks the stock is going down: many sales are planned months ahead under a
Rule 10b5-1 plan (marked), or pay for taxes and diversification.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time as clock
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, fields
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable, Protocol
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
SEARCH = "https://efts.sec.gov/LATEST/search-index"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{file}"
AGENT = "paperbot/1.0 (personal research tool)"
PAGE = 100  # full-text search gives 100 hits a request
RATE = 8  # requests a second to SEC (its limit is 10)
WORKERS = 4
SLACK = 0.01  # a price may be 1% outside the day's low-high: trades before 9:30 or after 16:00 aren't in the candle
CLOSES = time(22, 30)  # EDGAR takes filings until 22:00 ET (later ones are dated the next business day); 30 min to index
REREAD = 600  # seconds between reads of a day still taking filings
DAYS = 10  # filing days offered in the tab
TOP = 15  # largest sales and buys listed
SIDES = {"S": "sell", "P": "buy"}
OTHER = {
    "A": "awards (grants)", "M": "option exercises", "X": "option exercises", "O": "option exercises",
    "F": "shares withheld for tax or the exercise price", "G": "gifts", "C": "conversions", "D": "sold back to the company",
    "J": "other", "W": "wills and inheritance", "I": "plan transfers", "L": "small purchases", "K": "swaps",
    "U": "tendered in a merger", "E": "expirations", "H": "expirations", "Z": "voting trusts", "V": "voluntary reports",
}
TICKER = re.compile(r"^[A-Z]{1,5}([.-][A-Z]{1,2})?$")
NO_TICKER = {"NONE", "NA", "N", "NIL", "NULL"}  # what filers type when the company has no listed shares


def ticker(s: str) -> str:
    s = (s or "").strip().upper()
    return s if TICKER.match(s) and s not in NO_TICKER else ""


# ----- one line of a Form 4 -----


@dataclass
class Line:
    adsh: str  # the filing's accession number
    url: str  # its XML
    form: str  # 4 or 4/A
    filed: str  # the filing day, YYYY-MM-DD
    symbol: str
    company: str
    issuer_cik: str
    owner: str
    owner_cik: str
    role: str
    traded: str  # the transaction date, YYYY-MM-DD
    code: str  # S sale, P purchase, ...
    shares: float
    price: float | None  # per share, as filed (often a weighted average of several prices)
    owned_after: float | None
    direct: bool  # owned directly (False: through a trust, fund, spouse...)
    plan: bool  # under a Rule 10b5-1 trading plan (the form's box, or the line's footnote says so)
    checked: bool | None = None  # price within that day's candle; None: no candle or no price to check
    low: float | None = None
    high: float | None = None

    @property
    def value(self) -> float | None:
        return self.shares * self.price if self.price else None


def _text(node, path: str) -> str:
    if node is None:
        return ""
    hit = node.find(path + "/value")
    if hit is None:
        hit = node.find(path)
    return (hit.text or "").strip() if hit is not None and hit.text else ""


def _number(s: str) -> float | None:
    try:
        return float(s.replace(",", "")) if s else None
    except ValueError:
        return None


def _flag(node, path: str) -> bool:
    return _text(node, path).lower() in ("1", "true")


def _role(rel) -> str:
    out = []
    if _flag(rel, "isDirector"):
        out.append("Director")
    if _flag(rel, "isOfficer"):
        out.append(_text(rel, "officerTitle") or "Officer")
    if _flag(rel, "isTenPercentOwner"):
        out.append("10% owner")
    if _flag(rel, "isOther"):
        out.append(_text(rel, "otherText") or "Other")
    return ", ".join(out)


def parse(xml: str, adsh: str, url: str, form: str, filed: str) -> tuple[list[Line], dict[str, int]]:
    """A Form 4's sales and purchases, and how many lines of each other code it has."""
    root = ET.fromstring(xml.encode() if isinstance(xml, str) else xml)
    issuer = root.find("issuer")
    symbol = _text(issuer, "issuerTradingSymbol").upper()
    symbol = ticker(symbol)
    owners = root.findall("reportingOwner")
    names = [_text(o, "reportingOwnerId/rptOwnerName") for o in owners]
    roles = [_role(o.find("reportingOwnerRelationship")) for o in owners]
    plan_box = _flag(root, "aff10b5One")
    notes = {f.get("id"): (f.text or "") for f in root.findall("footnotes/footnote")}
    lines, others = [], {}
    for t in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        code = _text(t, "transactionCoding/transactionCode").upper()
        if code not in SIDES:
            if code:
                others[code] = others.get(code, 0) + 1
            continue
        shares = _number(_text(t, "transactionAmounts/transactionShares"))
        if not shares:
            continue
        refs = " ".join(notes.get(f.get("id"), "") for f in t.iter("footnoteId"))
        lines.append(Line(
            adsh=adsh, url=url, form=form, filed=filed, symbol=symbol, company=_text(issuer, "issuerName"),
            issuer_cik=_text(issuer, "issuerCik").lstrip("0"), owner=" / ".join(n for n in names if n),
            owner_cik=_text(owners[0], "reportingOwnerId/rptOwnerCik").lstrip("0") if owners else "",
            role="; ".join(dict.fromkeys(r for r in roles if r)), traded=_text(t, "transactionDate")[:10] or filed,
            code=code, shares=shares, price=_number(_text(t, "transactionAmounts/transactionPricePerShare")) or None,
            owned_after=_number(_text(t, "postTransactionAmounts/sharesOwnedFollowingTransaction")),
            direct=_text(t, "ownershipNature/directOrIndirectOwnership").upper() != "I",
            plan=plan_box or "10b5-1" in refs.replace("10b5–1", "10b5-1"),
        ))
    return lines, others


# ----- where filings and prices come from -----


class Source(Protocol):
    def listed(self, day: date) -> list[tuple[str, str, str]]:
        """(accession number, XML url, form) of every Form 4 and 4/A filed that day."""

    def document(self, url: str) -> str: ...


class Prices(Protocol):
    def ranges(self, symbols: list[str], start: date, end: date) -> dict[tuple[str, str], tuple[float, float]]:
        """(symbol, YYYY-MM-DD) -> (low, high) of each regular day's candle, prices as traded that day (not split-adjusted)."""


class Edgar:
    """SEC's EDGAR: full-text search to list a day's Form 4s, the archive to read them; at most RATE requests a second."""

    def __init__(self, agent: str | None = None, rate: float = RATE):
        self.agent = (agent or os.environ.get("SEC_USER_AGENT") or AGENT).strip()
        self._gap, self._next, self._lock = 1 / rate, 0.0, threading.Lock()

    def _get(self, url: str) -> bytes:
        with self._lock:
            wait = self._next - clock.monotonic()
            if wait > 0:
                clock.sleep(wait)
            self._next = max(self._next, clock.monotonic()) + self._gap
        req = urllib.request.Request(url, headers={"User-Agent": self.agent, "Accept-Encoding": "identity"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()

    def listed(self, day: date) -> list[tuple[str, str, str]]:
        out, seen, start, total = [], set(), 0, None
        while total is None or start < total:
            q = urllib.parse.urlencode({"forms": "4", "startdt": day.isoformat(), "enddt": day.isoformat(), "from": start})
            hits = json.loads(self._get(f"{SEARCH}?{q}"))["hits"]
            total = min(int(hits["total"]["value"]), 10_000)
            for h in hits["hits"]:
                adsh, _, name = h["_id"].partition(":")
                src = h["_source"]
                if src.get("file_type") not in ("4", "4/A") or not name.lower().endswith(".xml") or adsh in seen:
                    continue
                if src.get("file_date") != day.isoformat():
                    continue
                seen.add(adsh)
                cik = int((src.get("ciks") or ["0"])[0])
                out.append((adsh, ARCHIVE.format(cik=cik, folder=adsh.replace("-", ""), file=name), src.get("form") or "4"))
            if not hits["hits"]:
                break
            start += PAGE
        return out

    def document(self, url: str) -> str:
        return self._get(url).decode("utf-8", "replace")


class AlpacaPrices:
    """Daily candles from Alpaca (SIP), as traded that day."""

    def __init__(self, api_key: str, secret_key: str):
        from alpaca.data.historical.stock import StockHistoricalDataClient

        if not api_key or not secret_key:
            raise ValueError("ALPACA_API_KEY and ALPACA_SECRET_KEY must be set")
        self._client = StockHistoricalDataClient(api_key, secret_key, raw_data=True)

    def _bars(self, symbols: list[str], start: datetime, end: datetime) -> dict:
        from alpaca.data.enums import Adjustment, DataFeed
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame

        data = self._client.get_stock_bars(StockBarsRequest(symbol_or_symbols=symbols, timeframe=TimeFrame.Day, start=start,
                                                            end=end, feed=DataFeed.SIP, adjustment=Adjustment.RAW))
        return data if isinstance(data, dict) else {}

    def ranges(self, symbols: list[str], start: date, end: date) -> dict[tuple[str, str], tuple[float, float]]:
        t0 = datetime.combine(start, time(0), tzinfo=EASTERN)
        t1 = min(datetime.combine(end + timedelta(days=1), time(0), tzinfo=EASTERN),
                 datetime.now(timezone.utc) - timedelta(minutes=16))
        out: dict[tuple[str, str], tuple[float, float]] = {}
        if t0 >= t1:
            return out
        symbols = sorted({s for s in symbols if TICKER.match(s)})
        for i in range(0, len(symbols), 50):
            chunk = symbols[i:i + 50]
            try:
                parts = [self._bars(chunk, t0, t1)]
            except Exception:  # noqa: BLE001 - one symbol Alpaca doesn't know fails the request: ask one at a time
                parts = []
                for s in chunk:
                    try:
                        parts.append(self._bars([s], t0, t1))
                    except Exception:  # noqa: BLE001
                        pass
            for data in parts:
                for sym, rows in data.items():
                    for r in rows:
                        t = datetime.fromisoformat(str(r["t"]).replace("Z", "+00:00")).astimezone(EASTERN)
                        out[(sym, t.date().isoformat())] = (float(r["l"]), float(r["h"]))
        return out


def check(line: Line, ranges: dict) -> None:
    """Mark whether the line's price is within that day's candle (1% either way)."""
    hit = ranges.get(f"{line.symbol}|{line.traded}")
    line.low, line.high = (hit[0], hit[1]) if hit else (None, None)
    if not hit or not line.price:
        line.checked = None
    else:
        line.checked = hit[0] * (1 - SLACK) <= line.price <= hit[1] * (1 + SLACK)


# ----- reading a day, in the background, saved -----


def _line(d: dict) -> Line:
    names = {f.name for f in fields(Line)}
    ln = Line(**{k: v for k, v in d.items() if k in names})
    ln.symbol = ticker(ln.symbol)
    return ln


class Insiders:
    """Each filing day's Form 4s: read in the background, saved in `folder` as {day}.json; a day is read again every
    REREAD seconds until EDGAR has closed for it (22:00 ET, plus 30 minutes to index), then never again."""

    def __init__(self, source: Source, prices: Prices | None, folder: Path,
                 now: Callable[[], datetime] = lambda: datetime.now(EASTERN), background: bool = True):
        self.source, self.prices, self.folder = source, prices, Path(folder)
        self.now, self.background = now, background
        self._lock = threading.Lock()
        self._busy: dict[str, dict] = {}
        self._cache: dict[str, dict] = {}

    def _path(self, day: date) -> Path:
        return self.folder / f"{day.isoformat()}.json"

    def stored(self, day: date) -> dict:
        key = day.isoformat()
        with self._lock:
            if key not in self._cache:
                p = self._path(day)
                try:
                    self._cache[key] = json.loads(p.read_text()) if p.exists() else {}
                except (OSError, ValueError):
                    self._cache[key] = {}
            return self._cache[key]

    def _save(self, day: date, st: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self._path(day).with_suffix(".tmp")
        tmp.write_text(json.dumps(st))
        tmp.replace(self._path(day))
        with self._lock:
            self._cache[day.isoformat()] = st

    def busy(self, day: date) -> dict | None:
        with self._lock:
            b = self._busy.get(day.isoformat())
            return dict(b) if b else None

    def due(self, day: date, force: bool = False) -> bool:
        now = self.now().astimezone(EASTERN)
        if day > now.date() or day.weekday() >= 5 or self.busy(day):
            return False
        st = self.stored(day)
        if st.get("complete"):
            return False
        if force or not st.get("read"):
            return True
        return (now - datetime.fromisoformat(st["read"])).total_seconds() >= REREAD

    def read(self, day: date, force: bool = False) -> bool:
        """Start reading the day (in the background unless background=False); False if it isn't due or is being read."""
        with self._lock:
            if day.isoformat() in self._busy:
                return False
        if not self.due(day, force):
            return False
        with self._lock:
            if day.isoformat() in self._busy:
                return False
            self._busy[day.isoformat()] = {"done": 0, "of": None, "started": self.now().isoformat()}
        if self.background:
            threading.Thread(target=self._run, args=(day,), daemon=True).start()
        else:
            self._run(day)
        return True

    def _run(self, day: date) -> None:
        key = day.isoformat()
        try:
            self._read(day)
        except Exception as e:  # noqa: BLE001 - kept for the tab to show; the next read tries again
            st = dict(self.stored(day))
            st["error"] = f"{type(e).__name__}: {e}"[:300]
            st["read"] = self.now().isoformat()
            self._save(day, st)
        finally:
            with self._lock:
                self._busy.pop(key, None)

    def _read(self, day: date) -> None:
        key = day.isoformat()
        started = self.now().astimezone(EASTERN)
        st = dict(self.stored(day))
        filings: dict[str, dict] = dict(st.get("filings") or {})
        listed = self.source.listed(day)
        todo = [x for x in listed if x[0] not in filings]
        with self._lock:
            self._busy[key]["of"] = len(todo)
        failed: list[str] = []

        def one(x):
            adsh, url, form = x
            try:
                lines, others = parse(self.source.document(url), adsh, url, form, key)
                rec = {"form": form, "lines": [asdict(ln) for ln in lines], "others": others}
            except Exception:  # noqa: BLE001 - this filing is tried again on the next read
                rec = None
            with self._lock:
                self._busy[key]["done"] += 1
            return adsh, rec

        if todo:
            if self.background:
                with ThreadPoolExecutor(WORKERS) as pool:
                    results = list(pool.map(one, todo))
            else:
                results = [one(x) for x in todo]
            for adsh, rec in results:
                if rec is None:
                    failed.append(adsh)
                else:
                    filings[adsh] = rec
        ranges: dict = dict(st.get("ranges") or {})
        if self.prices is not None:
            want = {(ln["symbol"], ln["traded"]) for f in filings.values() for ln in f["lines"]
                    if ln["symbol"] and ln["price"] and f"{ln['symbol']}|{ln['traded']}" not in ranges}
            if want:
                days = [date.fromisoformat(t) for _, t in want]
                got = self.prices.ranges(sorted({s for s, _ in want}), min(days), max(days))
                for s, t in want:
                    hit = got.get((s, t))
                    if hit:
                        ranges[f"{s}|{t}"] = list(hit)
        st = {
            "day": key, "filings": filings, "ranges": ranges, "listed": len(listed), "failed": failed,
            "read": started.isoformat(), "prices": self.prices is not None, "error": None,
            # final once a read began after EDGAR closed for the day, with every filing read and prices to check against
            "complete": not failed and self.prices is not None and started >= datetime.combine(day, CLOSES, tzinfo=EASTERN),
        }
        self._save(day, st)

    def view(self, day: date) -> dict:
        self.read(day)
        return summary(self.stored(day), day, self.busy(day), self.now())


# ----- the tab's numbers -----


def _short(x: float) -> str:
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if x >= size:
            v = x / size
            return f"${v:.3g}{unit}" if v < 100 else f"${v:.0f}{unit}"
    return f"${x:,.0f}"


def _group(lines: list[Line]) -> dict:
    a = lines[0]
    valued = [ln for ln in lines if ln.value]
    shares = sum(ln.shares for ln in lines)
    value = sum(ln.value for ln in valued)
    traded = sorted({ln.traded for ln in lines})
    checks = {ln.checked for ln in lines}
    return {
        "symbol": a.symbol, "company": a.company, "owner": a.owner, "role": a.role, "side": SIDES[a.code],
        "shares": shares, "value": round(value, 2) if valued else None,
        "checked_value": round(sum(ln.value for ln in valued if ln.checked), 2),
        "checked_shares": sum(ln.shares for ln in lines if ln.checked),
        "unchecked_value": round(sum(ln.value for ln in valued if not ln.checked), 2),
        "unchecked_shares": sum(ln.shares for ln in lines if not ln.checked),
        "unchecked_lines": sum(1 for ln in lines if not ln.checked),
        "price": round(value / sum(ln.shares for ln in valued), 4) if valued else None,
        "low": min((ln.price for ln in valued), default=None), "high": max((ln.price for ln in valued), default=None),
        "lines": len(lines), "filings": len({ln.adsh for ln in lines}), "first": traded[0], "last": traded[-1],
        "check": "all" if checks == {True} else "none" if True not in checks else "some",
        "outside": sum(1 for ln in lines if ln.checked is False),
        "plan": "all" if all(ln.plan for ln in lines) else "some" if any(ln.plan for ln in lines) else "none",
        "direct": all(ln.direct for ln in lines),
        "owned_after": next((ln.owned_after for ln in reversed(lines) if ln.owned_after is not None), None),
        "link": a.url.rsplit("/", 1)[0] + "/",
    }


def _side(lines: list[Line], side: str) -> dict:
    mine = [ln for ln in lines if SIDES[ln.code] == side]
    ok = [ln for ln in mine if ln.checked]
    rest = [ln for ln in mine if not ln.checked]
    groups: dict[tuple, list[Line]] = {}
    for ln in mine:
        groups.setdefault((ln.symbol or ln.issuer_cik, ln.owner_cik or ln.owner), []).append(ln)
    out = sorted((_group(g) for g in groups.values()), key=lambda g: -(g["value"] or 0))
    value = sum(ln.value for ln in ok)
    noun = "sales" if side == "sell" else "purchases"
    head = (f"{len(ok)} {noun} by {len({ln.owner_cik for ln in ok})} insiders at {len({ln.symbol for ln in ok})} companies, "
            f"{_short(value)} across the lines whose price we could check." if ok else f"No {noun} whose price we could check.")
    return {
        "lines": len(ok), "value": round(value, 2), "shares": sum(ln.shares for ln in ok),
        "insiders": len({ln.owner_cik for ln in ok}), "companies": len({ln.symbol for ln in ok}),
        "headline": head, "plan_value": round(sum(ln.value for ln in ok if ln.plan), 2),
        "unchecked": len(rest), "unchecked_value": round(sum(ln.value or 0 for ln in rest), 2),
        "outside": sum(1 for ln in rest if ln.checked is False), "groups": out,
        # the largest by checked dollars (what the totals count), and apart, what the totals leave out
        "top": sorted((g for g in out if g["checked_value"]), key=lambda g: -g["checked_value"])[:TOP],
        "held_out": sorted((g for g in out if g["unchecked_lines"]), key=lambda g: -g["unchecked_value"])[:TOP],
    }


def summary(st: dict, day: date, busy: dict | None, now: datetime) -> dict:
    lines: list[Line] = []
    others: dict[str, int] = {}
    amended = 0
    ranges = st.get("ranges") or {}
    for f in (st.get("filings") or {}).values():
        if f.get("form") != "4":
            amended += 1
            continue
        for k, n in (f.get("others") or {}).items():
            label = OTHER.get(k, "other")
            others[label] = others.get(label, 0) + n
        for d in f["lines"]:
            ln = _line(d)
            check(ln, ranges)
            lines.append(ln)
    sell, buy = _side(lines, "sell"), _side(lines, "buy")
    companies: dict[str, dict] = {}
    for g in sell["groups"] + buy["groups"]:
        c = companies.setdefault(g["symbol"] or g["company"], {
            "symbol": g["symbol"], "company": g["company"], "sold": 0.0, "sold_shares": 0.0, "bought": 0.0,
            "bought_shares": 0.0, "sellers": 0, "buyers": 0, "unchecked": 0})
        side = "sold" if g["side"] == "sell" else "bought"
        c[side] += g["checked_value"]
        c[side + "_shares"] += g["checked_shares"]
        c["sellers" if g["side"] == "sell" else "buyers"] += 1
        c["unchecked"] += g["check"] != "all"
    rows = sorted(companies.values(), key=lambda c: -(c["sold"] + c["bought"]))
    return {
        "day": day.isoformat(), "read": st.get("read"), "complete": bool(st.get("complete")), "busy": busy,
        "error": st.get("error"), "listed": st.get("listed"), "failed": len(st.get("failed") or []),
        "prices": st.get("prices", True), "filings": sum(1 for f in (st.get("filings") or {}).values() if f.get("form") == "4"),
        "amended": amended, "others": dict(sorted(others.items(), key=lambda kv: -kv[1])),
        "sell": {k: v for k, v in sell.items() if k != "groups"}, "buy": {k: v for k, v in buy.items() if k != "groups"},
        "companies": rows, "now": now.isoformat(),
    }


def days(now: datetime, n: int = DAYS) -> list[str]:
    """The last n weekdays (ET), newest first; today only from 06:00 ET (before that almost nothing is filed)."""
    d = now.astimezone(EASTERN)
    day = d.date() if d.time() >= time(6) else d.date() - timedelta(days=1)
    out = []
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day -= timedelta(days=1)
    return out


_held: dict = {}


def insiders_for(folder: Path) -> Insiders:
    """One reader per process; prices from Alpaca when its keys are set (else nothing is checked)."""
    if "it" not in _held:
        prices = None
        try:
            prices = AlpacaPrices(os.environ.get("ALPACA_API_KEY", ""), os.environ.get("ALPACA_SECRET_KEY", ""))
        except (ValueError, ImportError):
            pass
        _held["it"] = Insiders(Edgar(), prices, folder)
    return _held["it"]


def brief(st: dict) -> dict:
    """A day's totals for the day picker: checked sales and purchases in dollars (nothing if it hasn't been read)."""
    if not st.get("read"):
        return {"read": False}
    ranges, out = st.get("ranges") or {}, {"sold": 0.0, "bought": 0.0}
    for f in (st.get("filings") or {}).values():
        if f.get("form") != "4":
            continue
        for d in f["lines"]:
            ln = _line(d)
            check(ln, ranges)
            if ln.checked:
                out["sold" if ln.code == "S" else "bought"] += ln.value
    return {"read": True, "complete": bool(st.get("complete")), "sold": round(out["sold"], 2), "bought": round(out["bought"], 2)}
