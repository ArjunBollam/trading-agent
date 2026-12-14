"""Market psychology: what traders online are saying, read twice a day (config psychology.at), for the web page's
Market psychology tab. Information only: nothing here places an order or tells anyone to.

Where it reads from, and what each source really gives:

    StockTwits      the SPY and QQQ streams and the trending stream (public API). Many messages carry the author's
                    own Bullish or Bearish tag; those tags are counted as they are.
    Cboe            the daily put/call ratios Cboe publishes: real money in calls against puts.
    Yahoo Finance   headlines for SPY, QQQ, DIA and IWM (RSS). Yahoo's comment sections have no public feed.
    Benzinga        Benzinga's own news feed (its website), in place of its Facebook page.
    Reddit          r/wallstreetbets, r/stocks, r/Daytrading, r/WallstreetWhales, r/investing: posts and every
                    comment, through Reddit's API, once REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET are in .env.
                    Reddit blocks reading without them.
    Pasted text     anything the trader copies from a Reddit thread or a Facebook group or page and pastes on the
                    tab. Facebook has no API for groups (Meta removed it in April 2024) and pages need a
                    Meta-approved business app, so pasting is the only way in for those.

Every line of text is counted by code first: words that lean bullish or bearish, mentions of calls and puts, and
tickers. Those counts are what the page shows as numbers. Claude then reads a sample of the text with the counts
and writes the summary: the mood, calls against puts, the crowd's psychology and each source's lean. Its answer is
checked before it's shown: a quote that isn't word for word in the text it was given, a source it wasn't given, or a
percentage that isn't in its data is dropped, and the number dropped is shown.
"""

from __future__ import annotations

import base64
import json
import os
import re
import threading
import time as _time
import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from html import unescape
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X) paperbot/1.0 (personal market sentiment reader)"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# Every source the trader asked for, in the order the page lists them. weight: how much a source counts in the
# overall crowd lean (WallStreetBets and the Stock Options Traders group were asked to come first).
SOURCES: list[dict] = [
    {"id": "wsb", "name": "r/wallstreetbets", "kind": "reddit", "sub": "wallstreetbets", "weight": 2,
     "url": "https://www.reddit.com/r/wallstreetbets/"},
    {"id": "fb_sot", "name": "Stock Options Traders (Facebook group)", "kind": "paste", "weight": 2,
     "url": "https://www.facebook.com/groups/1236843014530640",
     "note": "Facebook has no API for groups (Meta removed it in April 2024). Paste posts and comments into the paste box."},
    {"id": "stocks", "name": "r/stocks", "kind": "reddit", "sub": "stocks", "weight": 1,
     "url": "https://www.reddit.com/r/stocks/"},
    {"id": "daytrading", "name": "r/Daytrading", "kind": "reddit", "sub": "Daytrading", "weight": 1,
     "url": "https://www.reddit.com/r/Daytrading/"},
    {"id": "whales", "name": "r/WallstreetWhales", "kind": "reddit", "sub": "WallstreetWhales", "weight": 1,
     "url": "https://www.reddit.com/r/WallstreetWhales/"},
    {"id": "investing", "name": "r/investing", "kind": "reddit", "sub": "investing", "weight": 1,
     "url": "https://www.reddit.com/r/investing/"},
    {"id": "muse", "name": "More Reddit and X (via Muse)", "kind": "muse", "weight": 1, "url": "",
     "note": "Posts from Muse's emailed digest whose source isn't listed above (r/options, r/thetagang, X replies...)."},
    {"id": "stocktwits", "name": "StockTwits", "kind": "stocktwits", "weight": 1, "url": "https://stocktwits.com/"},
    {"id": "cboe", "name": "Cboe put/call ratios", "kind": "cboe", "weight": 0,
     "url": "https://www.cboe.com/us/options/market_statistics/daily/"},
    {"id": "yahoo", "name": "Yahoo Finance headlines", "kind": "rss", "weight": 0, "url": "https://finance.yahoo.com",
     "feed": "https://feeds.finance.yahoo.com/rss/2.0/headline?s=SPY,QQQ,DIA,IWM&region=US&lang=en-US",
     "note": "Headlines for SPY, QQQ, DIA and IWM. Yahoo's comment sections have no public feed."},
    {"id": "benzinga", "name": "Benzinga", "kind": "rss", "weight": 0, "url": "https://www.facebook.com/Benzinga",
     "feed": "https://www.benzinga.com/feed",
     "note": "Benzinga's own news feed (its website), in place of its Facebook page."},
    {"id": "fb_trendspider", "name": "TrendSpider (Facebook)", "kind": "paste", "weight": 1,
     "url": "https://www.facebook.com/trendspider"},
    {"id": "fb_ashcrypto", "name": "Ash Crypto (Facebook)", "kind": "paste", "weight": 1,
     "url": "https://www.facebook.com/Ashcryptoreal"},
    {"id": "fb_watcherguru", "name": "Watcher Guru (Facebook)", "kind": "paste", "weight": 1,
     "url": "https://www.facebook.com/WatcherGuru"},
    {"id": "other", "name": "Other pasted text", "kind": "paste", "weight": 1, "url": ""},
]
BY_ID = {s["id"]: s for s in SOURCES}
FB_PAGE_NOTE = "Facebook pages can only be read by a Meta-approved business app. Paste posts you read into the paste box."
NEWS = {"yahoo", "benzinga"}  # media, not the crowd: shown, but not counted in the crowd's lean

# ---- counting ------------------------------------------------------------------------------------------------------

_W = r"(?<![\w$])"  # starts a word
BULL = re.compile(_W + r"(bulls?|bullish|moon(?:ing)?|rocket(?:ing)?|rip(?:ping)?|rall(?:y|ying|ied)|breakouts?|"
                  r"btf?d|buy(?:ing)? the dip|all[- ]time highs?|ath|green|pump(?:ing|ed)?|squeez(?:e|ing)|longs|"
                  r"calls|call options?|going up|to the moon|bottom is in|undervalued|"
                  r"\d{2,5}(?:\.\d{1,2})?c)(?!\w)|🚀|📈|🐂", re.I)
BEAR = re.compile(_W + r"(bears?|bearish|crash(?:ing|ed)?|dump(?:ing|ed)?|red|tank(?:ing|ed)?|drill(?:ing|ed)?|"
                  r"puts|put options?|recession|sell[- ]?off|collaps(?:e|ing)|bubble|overvalued|rug ?pull(?:ed)?|"
                  r"shorts|shorting|going down|top is in|capitulat(?:e|ion|ing)|"
                  r"\d{2,5}(?:\.\d{1,2})?p)(?!\w)|📉|🐻", re.I)
CALLS = re.compile(_W + r"(calls|call options?|\d{2,5}(?:\.\d{1,2})?c)(?!\w)", re.I)
PUTS = re.compile(_W + r"(puts|put options?|\d{2,5}(?:\.\d{1,2})?p)(?!\w)", re.I)
CASHTAG = re.compile(r"\$([A-Za-z]{1,5})(?:\.X)?(?![A-Za-z])")
TICKERS = set("""SPY QQQ IWM DIA SPX NDX VIX TSLA NVDA AAPL MSFT AMZN META GOOGL GOOG AMD PLTR SMCI MSTR COIN NFLX AVGO
MU INTC GME AMC HOOD SOFI RIVN LCID NIO BABA TSM UVXY SQQQ TQQQ SOXL SOXS TLT GLD SLV USO XLF XLE ARKK SNOW CRWD
UBER SHOP RDDT IBIT ORCL CRM ADBE QCOM LULU NKE WMT COST JPM GS BAC""".split())
BARE = re.compile(r"(?<![\w$])([A-Z]{2,5})(?![\w])")
NOT_TICKERS = {"DD", "YOLO", "CEO", "USA", "US", "IPO", "ETF", "FOMC", "CPI", "GDP", "AI", "EOD", "ATH", "IMO", "LOL",
               "OTM", "ITM", "ATM", "DTE", "IV", "PM", "AM", "THE", "AND", "FED", "SEC", "EPS", "PE", "TA", "WSB", "OK"}


def count(text: str) -> dict:
    """One piece of text: how many bullish and bearish words, calls and puts mentions, and the tickers it names."""
    tickers = {m.upper() for m in CASHTAG.findall(text)} - NOT_TICKERS
    tickers |= {m for m in BARE.findall(text) if m in TICKERS}
    return {"bull": len(BULL.findall(text)), "bear": len(BEAR.findall(text)), "calls": len(CALLS.findall(text)),
            "puts": len(PUTS.findall(text)), "tickers": sorted(tickers)}


@dataclass
class Item:
    source: str
    kind: str  # post, comment, message, headline, pasted line
    text: str
    score: int = 0  # Reddit upvotes; StockTwits likes
    tag: str | None = None  # StockTwits: the author's own Bullish / Bearish tag
    t: float | None = None  # when it was written (epoch seconds), if known


@dataclass
class Tally:
    items: int = 0
    by_kind: Counter = field(default_factory=Counter)
    bullish: int = 0  # items with more bullish than bearish words
    bearish: int = 0
    neutral: int = 0  # neither, or as many of each
    calls: int = 0
    puts: int = 0
    tagged_bull: int = 0
    tagged_bear: int = 0
    tickers: Counter = field(default_factory=Counter)

    def add(self, it: Item) -> None:
        c = count(it.text)
        self.items += 1
        self.by_kind[it.kind] += 1
        if c["bull"] > c["bear"]:
            self.bullish += 1
        elif c["bear"] > c["bull"]:
            self.bearish += 1
        else:
            self.neutral += 1
        self.calls += c["calls"]
        self.puts += c["puts"]
        self.tickers.update(c["tickers"])
        if it.tag == "Bullish":
            self.tagged_bull += 1
        elif it.tag == "Bearish":
            self.tagged_bear += 1

    @staticmethod
    def lean(up: int, down: int) -> float | None:
        """-100 (all bearish) to +100 (all bullish), of the items that lean either way."""
        return round((up - down) / (up + down) * 100, 1) if up + down else None

    def to_json(self) -> dict:
        tagged = self.tagged_bull + self.tagged_bear
        return {"items": self.items, "by_kind": dict(self.by_kind), "bullish": self.bullish, "bearish": self.bearish,
                "neutral": self.neutral, "lean": self.lean(self.bullish, self.bearish), "calls": self.calls,
                "puts": self.puts, "tagged_bull": self.tagged_bull, "tagged_bear": self.tagged_bear,
                "tagged_lean": self.lean(self.tagged_bull, self.tagged_bear) if tagged else None,
                "tickers": self.tickers.most_common(12)}


MIN_FOR_LEAN = 20  # a source counts in the overall lean once this many of its items lean either way


def source_lean(t: dict) -> tuple[float | None, str]:
    """The lean a source counts with: StockTwits authors' own tags when there are enough, else the word count."""
    if t.get("tagged_bull", 0) + t.get("tagged_bear", 0) >= MIN_FOR_LEAN:
        return t["tagged_lean"], "tags"
    if t.get("bullish", 0) + t.get("bearish", 0) >= MIN_FOR_LEAN:
        return t["lean"], "words"
    return None, ""


def overall(tallies: dict[str, dict]) -> dict:
    """The crowd's lean: each source's lean weighted by SOURCES weight, news left out. Which sources counted."""
    total = weight = 0.0
    used = []
    calls = puts = 0
    for sid, t in tallies.items():
        if sid in NEWS or sid == "cboe":
            continue
        calls += t.get("calls", 0)
        puts += t.get("puts", 0)
        lean, how = source_lean(t)
        w = BY_ID.get(sid, {}).get("weight", 1)
        if lean is None or not w:
            continue
        total += lean * w
        weight += w
        used.append({"source": sid, "lean": lean, "weight": w, "how": how})
    return {"lean": round(total / weight, 1) if weight else None, "used": used, "calls": calls, "puts": puts,
            "calls_share": round(calls / (calls + puts) * 100, 1) if calls + puts else None}


# ---- reading the sources -------------------------------------------------------------------------------------------


class SourceError(Exception):
    pass


def _get(http: Any, url: str, **kw: Any) -> Any:
    r = http.get(url, headers={"User-Agent": UA, **kw.pop("headers", {})}, timeout=25, **kw)
    if r.status_code != 200:
        raise SourceError(f"HTTP {r.status_code} from {url.split('?')[0]}")
    return r


def _ts(iso: str) -> float | None:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


def stocktwits(http: Any, symbols: list[str], pages: int) -> tuple[list[Item], str, int]:
    """Messages from each symbol's stream and the trending stream, newest first, older pages through the cursor."""
    seen: set[int] = set()
    items: list[Item] = []
    calls = 0
    streams = [f"symbol/{s.upper()}" for s in symbols] + ["trending"]
    for stream in streams:
        before = None
        for _ in range(pages if stream != "trending" else max(1, pages // 2)):
            url = f"https://api.stocktwits.com/api/2/streams/{stream}.json" + (f"?max={before}" if before else "")
            calls += 1
            data = _get(http, url).json()
            for m in data.get("messages") or []:
                if m.get("id") in seen:
                    continue
                seen.add(m.get("id"))
                tag = ((m.get("entities") or {}).get("sentiment") or {}).get("basic")
                items.append(Item("stocktwits", "message", str(m.get("body") or ""), int((m.get("likes") or {})
                                  .get("total") or 0), tag if tag in ("Bullish", "Bearish") else None,
                                  _ts(m.get("created_at", ""))))
            cur = data.get("cursor") or {}
            if not cur.get("more") or not cur.get("max"):
                break
            before = cur["max"]
    times = [i.t for i in items if i.t]
    span = ""
    if times:
        span = f"messages from the last {max(1, round((max(times) - min(times)) / 3600))} h"
    return items, f"{len(items)} messages ({', '.join(symbols)} and trending){', ' + span if span else ''}", calls


CBOE_KEYS = {"TOTAL PUT/CALL RATIO": "total", "EQUITY PUT/CALL RATIO": "equity", "INDEX PUT/CALL RATIO": "index",
             "SPX + SPXW + SPXO PUT/CALL RATIO": "spx", "EXCHANGE TRADED PRODUCTS PUT/CALL RATIO": "etp"}


def cboe(http: Any, today: date, days: int = 5) -> tuple[list[dict], str, int]:
    """Cboe's daily put/call ratios for the last few trading days, newest first. A day not yet published (or a
    weekend or holiday) is skipped."""
    out: list[dict] = []
    calls = 0
    d = today
    while len(out) < days and calls < days + 6:
        calls += 1
        try:
            data = _get(http, f"https://cdn.cboe.com/data/us/options/market_statistics/daily/{d.isoformat()}"
                              "_daily_options").json()
        except (SourceError, ValueError):
            data = None
        if data and data.get("ratios"):
            row = {"date": d.isoformat()}
            for r in data["ratios"]:
                key = CBOE_KEYS.get(str(r.get("name", "")).upper())
                if key:
                    try:
                        row[key] = float(r["value"])
                    except (TypeError, ValueError):
                        pass
            if "total" in row:
                out.append(row)
        d -= timedelta(days=1)
    if not out:
        raise SourceError("Cboe published no put/call ratios for the last trading days")
    return out, f"put/call ratios for {len(out)} trading days, latest {out[0]['date']}", calls


_TAG = re.compile(r"<[^>]+>")


def _clean(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(_TAG.sub(" ", html or ""))).strip()


def rss(http: Any, sid: str, url: str, limit: int = 40) -> tuple[list[Item], str, int]:
    """Headlines (title and the first part of the description) from an RSS feed."""
    root = ET.fromstring(_get(http, url).content)
    items = []
    for node in root.iter("item"):
        title = _clean(node.findtext("title") or "")
        if not title:
            continue
        desc = _clean(node.findtext("description") or "")[:240]
        t = None
        when = node.findtext("pubDate")
        if when:
            try:
                from email.utils import parsedate_to_datetime

                t = parsedate_to_datetime(when).timestamp()
            except (TypeError, ValueError):
                t = None
        items.append(Item(sid, "headline", title + (f". {desc}" if desc and desc != title else ""), t=t))
        if len(items) >= limit:
            break
    return items, f"{len(items)} headlines", 1


class Reddit:
    """Reddit's API with an app's own keys (application-only OAuth: no Reddit password). Reads public posts and
    comments only. Waits when Reddit's rate limit says to, and stops at max_requests."""

    def __init__(self, http: Any, client_id: str, secret: str, username: str = "", max_requests: int = 900,
                 sleep: Callable[[float], None] = _time.sleep):
        self.http, self.cid, self.secret, self.max, self.sleep = http, client_id, secret, max_requests, sleep
        self.ua = f"macos:paperbot-sentiment:1.0 (by /u/{username})" if username else "macos:paperbot-sentiment:1.0"
        self.token: str | None = None
        self.calls = 0

    def _auth(self) -> None:
        basic = base64.b64encode(f"{self.cid}:{self.secret}".encode()).decode()
        r = self.http.post("https://www.reddit.com/api/v1/access_token", data={"grant_type": "client_credentials"},
                           headers={"Authorization": f"Basic {basic}", "User-Agent": self.ua}, timeout=25)
        self.calls += 1
        if r.status_code != 200:
            raise SourceError(f"Reddit refused the API keys (HTTP {r.status_code}): {r.text[:160]}")
        tok = r.json().get("access_token")
        if not tok:
            raise SourceError(f"Reddit gave no access token: {r.text[:160]}")
        self.token = tok

    def get(self, path: str, params: dict | None = None) -> Any:
        if self.calls >= self.max:
            raise SourceError("budget")
        if not self.token:
            self._auth()
        r = self.http.get(f"https://oauth.reddit.com{path}", params={**(params or {}), "raw_json": 1},
                          headers={"Authorization": f"Bearer {self.token}", "User-Agent": self.ua}, timeout=25)
        self.calls += 1
        try:
            left, reset = float(r.headers.get("x-ratelimit-remaining", 99)), float(r.headers.get("x-ratelimit-reset", 0))
        except ValueError:
            left, reset = 99.0, 0.0
        if left < 2 and reset:
            self.sleep(reset + 1)
        if r.status_code == 429:
            self.sleep(max(reset, 10))
            return self.get(path, params)
        if r.status_code != 200:
            raise SourceError(f"Reddit API HTTP {r.status_code} for {path}")
        return r.json()

    @staticmethod
    def _walk(children: list, out: list[dict], more: list[str]) -> None:
        for c in children or []:
            kind, d = c.get("kind"), c.get("data") or {}
            if kind == "more":
                more.extend(x for x in d.get("children") or [] if x)
            elif kind == "t1":
                out.append(d)
                rep = d.get("replies")
                if isinstance(rep, dict):
                    Reddit._walk((rep.get("data") or {}).get("children") or [], out, more)

    def thread(self, post_id: str) -> tuple[list[dict], int]:
        """Every comment of a post, the hidden "load more" ones included, and how many "load more" ids were left
        unread when the request budget ran out."""
        data = self.get(f"/comments/{post_id}", {"limit": 500, "depth": 50, "sort": "top"})
        comments: list[dict] = []
        more: list[str] = []
        if isinstance(data, list) and len(data) > 1:
            self._walk(((data[1] or {}).get("data") or {}).get("children") or [], comments, more)
        while more:
            batch, more = more[:100], more[100:]
            try:
                got = self.get("/api/morechildren", {"link_id": f"t3_{post_id}", "children": ",".join(batch),
                                                     "api_type": "json", "limit_children": False})
            except SourceError as e:
                if str(e) == "budget":
                    return comments, len(batch) + len(more)
                raise
            things = ((got.get("json") or {}).get("data") or {}).get("things") or []
            for th in things:
                d = th.get("data") or {}
                if th.get("kind") == "t1":
                    comments.append(d)
                elif th.get("kind") == "more":
                    more.extend(x for x in d.get("children") or [] if x)
        return comments, 0

    def subreddit(self, sid: str, sub: str, posts: int) -> tuple[list[Item], str]:
        listing = self.get(f"/r/{sub}/hot", {"limit": posts})
        items: list[Item] = []
        read = reported = left = 0
        for ch in (listing.get("data") or {}).get("children") or []:
            p = ch.get("data") or {}
            if not p.get("id"):
                continue
            items.append(Item(sid, "post", f"{p.get('title', '')}. {p.get('selftext', '')}"[:4000],
                              int(p.get("score") or 0), t=p.get("created_utc")))
            reported += int(p.get("num_comments") or 0)
            try:
                comments, unread = self.thread(p["id"])
            except SourceError as e:
                if str(e) == "budget":
                    left += int(p.get("num_comments") or 0)
                    continue
                raise
            left += unread
            for c in comments:
                body = str(c.get("body") or "")
                if body in ("[deleted]", "[removed]") or not body.strip():
                    continue
                items.append(Item(sid, "comment", body[:4000], int(c.get("score") or 0), t=c.get("created_utc")))
                read += 1
        note = f"{len(items) - read} hot posts, {read:,} comments read (Reddit counts {reported:,} on those posts)"
        if left:
            note += f"; about {left:,} not read when this read's {self.max} API calls ran out"
        return items, note


# ---- pasted text ---------------------------------------------------------------------------------------------------

JUNK = re.compile(r"^(reply|share|report|save|follow|following|like|comment|comments|see more|see less|view more.*|"
                  r"view all.*|most relevant|newest|top contributor|author|admin|moderator|edited|award|give award|"
                  r"level \d+|\d+[smhdwy]|\d+ (?:points?|upvotes?|votes?|comments?|replies|reply|likes?|shares?|"
                  r"reactions?)|·|vote|upvote|downvote|sort by.*|write a comment.*|"
                  r"(?:\d+\s*)?(?:min|hr|hour|day|week)s? ago)$", re.I)


def paste_lines(text: str) -> list[str]:
    """The lines of a pasted page that are someone's words: buttons, counters and repeats left out, and lines of
    fewer than four words too (usernames, timestamps)."""
    out, seen = [], set()
    for raw in text.splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if not line or JUNK.match(line) or len(line.split()) < 4:
            continue
        key = line.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(line[:2000])
    return out


MAX_PASTE = 500_000  # characters in one paste
MAX_PASTES_TOTAL = 4_000_000


class Store:
    """logs/psychology/: latest.json (the newest read), history.jsonl (one line per read), status.json (a read in
    progress or its error) and pastes.json (pasted text)."""

    def __init__(self, folder: Path):
        self.dir = Path(folder) / "psychology"
        self.lock = threading.Lock()

    def _read(self, name: str, default: Any) -> Any:
        try:
            return json.loads((self.dir / name).read_text())
        except (OSError, ValueError):
            return default

    def _write(self, name: str, data: Any) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / f".{name}.{uuid.uuid4().hex}.tmp"
        tmp.write_text(json.dumps(data, indent=1, default=str))
        os.replace(tmp, self.dir / name)

    def latest(self) -> dict | None:
        return self._read("latest.json", None)

    def status(self) -> dict:
        return self._read("status.json", {})

    def set_status(self, **kw: Any) -> None:
        with self.lock:
            self._write("status.json", kw)

    def history(self, n: int = 60) -> list[dict]:
        try:
            lines = (self.dir / "history.jsonl").read_text().splitlines()[-n:]
        except OSError:
            return []
        out = []
        for ln in lines:
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
        return out

    def save(self, result: dict) -> None:
        with self.lock:
            self._write("latest.json", result)
            ov = result.get("overall") or {}
            cb = (result.get("cboe") or [{}])[0] if result.get("cboe") else {}
            line = {"at": result["at"], "lean": ov.get("lean"), "calls_share": ov.get("calls_share"),
                    "mood": (result.get("summary") or {}).get("mood"), "items": result.get("items"),
                    "cboe_date": cb.get("date"), "cboe_total": cb.get("total"), "cboe_equity": cb.get("equity")}
            self.dir.mkdir(parents=True, exist_ok=True)
            with (self.dir / "history.jsonl").open("a") as f:
                f.write(json.dumps(line) + "\n")

    def pastes(self) -> list[dict]:
        return self._read("pastes.json", [])

    def add_paste(self, source: str, text: str, now: datetime) -> dict:
        if source not in BY_ID or BY_ID[source]["kind"] not in ("paste", "reddit"):
            raise ValueError("pick where the text is from")
        text = (text or "").strip()
        if not text:
            raise ValueError("nothing pasted")
        if len(text) > MAX_PASTE:
            raise ValueError(f"too long: at most {MAX_PASTE:,} characters in one paste")
        lines = paste_lines(text)
        if not lines:
            raise ValueError("no lines of four or more words in the pasted text")
        with self.lock:
            pastes = self._read("pastes.json", [])
            while pastes and sum(len(p["text"]) for p in pastes) + len(text) > MAX_PASTES_TOTAL:
                pastes.pop(0)
            p = {"id": uuid.uuid4().hex[:12], "source": source, "at": now.isoformat(), "chars": len(text),
                 "lines": len(lines), "text": text}
            pastes.append(p)
            self._write("pastes.json", pastes)
        return {k: v for k, v in p.items() if k != "text"}

    def delete_paste(self, pid: str) -> bool:
        with self.lock:
            pastes = self._read("pastes.json", [])
            keep = [p for p in pastes if p.get("id") != pid]
            if len(keep) == len(pastes):
                return False
            self._write("pastes.json", keep)
            return True


def fresh_pastes(pastes: list[dict], now: datetime, hours: int) -> list[dict]:
    cut = now - timedelta(hours=hours)
    out = []
    for p in pastes:
        try:
            if datetime.fromisoformat(p["at"]) >= cut:
                out.append(p)
        except (KeyError, ValueError):
            continue
    return out


# ---- when to read --------------------------------------------------------------------------------------------------


def last_slot(now: datetime, times: list[time], tz: ZoneInfo) -> datetime:
    """The most recent scheduled read time at or before now."""
    local = now.astimezone(tz)
    best = None
    for back in (0, 1):
        d = local.date() - timedelta(days=back)
        for t in times:
            slot = datetime.combine(d, t, tzinfo=tz)
            if slot <= local and (best is None or slot > best):
                best = slot
    return best  # type: ignore[return-value]


def next_slot(now: datetime, times: list[time], tz: ZoneInfo) -> datetime:
    local = now.astimezone(tz)
    for ahead in (0, 1):
        d = local.date() + timedelta(days=ahead)
        for t in sorted(times):
            slot = datetime.combine(d, t, tzinfo=tz)
            if slot > local:
                return slot
    raise AssertionError("unreachable")


def due(now: datetime, latest: dict | None, times: list[time], tz: ZoneInfo) -> bool:
    """A read is due when none has been made since the last scheduled time (a time missed while the computer slept
    is made up when it wakes)."""
    if not latest or not latest.get("at"):
        return True
    try:
        last = datetime.fromisoformat(latest["at"])
    except ValueError:
        return True
    return last < last_slot(now, times, tz)


# ---- Claude's summary ----------------------------------------------------------------------------------------------

SYSTEM = """You summarise market sentiment for one trader's own research page, a tool they run on their computer. \
Twice a day you get what traders online wrote (Reddit, a Facebook options group, StockTwits, pasted text), news \
headlines, Cboe's put/call ratios, and counts made by code. Say what the crowd thinks and feels.

How to answer:
- mood: the crowd's overall lean from what you read, not the news.
- headline: one line, under 140 characters. summary: 3 to 6 sentences on what the majority expects (rising or falling \
market), what they're buying (calls or puts), what they fear or chase, and whether the loudest sources agree.
- calls_vs_puts: 2 to 4 sentences: what the crowd says it's buying, and how that compares with Cboe's put/call ratios \
(real money). Say if the talk and the money disagree.
- psychology: 2 to 6 named states of mind you can see (fear, greed, FOMO, euphoria, denial, capitulation, \
complacency, revenge trading, hedging...). Each with what shows it, a short quote copied word for word from the text \
you were given (under 200 characters; "" if none fits) and the source id it came from.
- sources: one entry per source id you were given text for: its lean ("bearish", "mixed", "bullish" or "too little") \
and one sentence on what it's focused on.
- themes: 2 to 5 topics the crowd keeps returning to (a ticker, an event, a level).
- contrarian: one or two sentences on what history says when a crowd leans like this one. Keep it general.
- Prioritise r/wallstreetbets (id wsb) and the Stock Options Traders Facebook group (id fb_sot) when they have text.
- Don't write numbers or percentages of your own: the page shows the counts beside your text. You may repeat a \
number exactly as the data gives it (a put/call ratio, a price someone wrote).
- Describe the crowd. Do not tell the trader to buy, sell or hold anything, and never suggest placing orders."""

LEANS = ["bearish", "mixed", "bullish", "too little"]
SCHEMA: dict = {
    "type": "object", "additionalProperties": False,
    "required": ["mood", "headline", "summary", "calls_vs_puts", "psychology", "sources", "themes", "contrarian"],
    "properties": {
        "mood": {"type": "string", "enum": ["very bearish", "bearish", "mixed", "bullish", "very bullish"]},
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "calls_vs_puts": {"type": "string"},
        "psychology": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["name", "text", "quote", "source"],
            "properties": {"name": {"type": "string"}, "text": {"type": "string"}, "quote": {"type": "string"},
                           "source": {"type": "string"}}}},
        "sources": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["source", "lean", "note"],
            "properties": {"source": {"type": "string"}, "lean": {"type": "string", "enum": LEANS},
                           "note": {"type": "string"}}}},
        "themes": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["topic", "text"],
            "properties": {"topic": {"type": "string"}, "text": {"type": "string"}}}},
        "contrarian": {"type": "string"},
    },
}


def _spread(seq: list, n: int) -> list:
    """n items picked evenly through seq (so a long paste is sampled from start to end, not just its top)."""
    if len(seq) <= n:
        return list(seq)
    step = len(seq) / n
    return [seq[int(i * step)] for i in range(n)]


def sample(items: list[Item], per_source: int = 160, chars: int = 300) -> dict[str, list[str]]:
    """What Claude reads of each source: posts and the most upvoted comments for Reddit; the rest spread evenly."""
    by: dict[str, list[Item]] = {}
    for it in items:
        by.setdefault(it.source, []).append(it)
    out: dict[str, list[str]] = {}
    for sid, its in by.items():
        posts = [i for i in its if i.kind == "post"]
        rest = [i for i in its if i.kind != "post"]
        if any(i.kind == "comment" for i in rest):
            rest = sorted(rest, key=lambda i: -i.score)[:per_source]
        else:
            rest = _spread(rest, per_source)
        n = 2 if BY_ID.get(sid, {}).get("weight", 1) >= 2 else 1  # the two sources asked to come first get more room
        picked = posts[:20 * n] + rest[:per_source * n]
        out[sid] = [_flat(i.text)[:chars] + (f" [{i.tag}]" if i.tag else "") for i in picked]
    return out


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def prompt(now: datetime, tallies: dict[str, dict], ov: dict, cboe_rows: list[dict], texts: dict[str, list[str]],
           notes: dict[str, str]) -> str:
    out = [f"Time now: {now:%A %Y-%m-%d %H:%M} ET.", ""]
    if cboe_rows:
        out.append("Cboe put/call ratios (puts traded ÷ calls traded), newest first:")
        for r in cboe_rows:
            out.append(f"- {r['date']}: total {r.get('total')}, equity {r.get('equity')}, index {r.get('index')}, "
                       f"SPX {r.get('spx')}")
        out.append("")
    out.append("Counts made by code (a line leans bullish if it has more bullish words than bearish ones; lean is -100 "
               "all bearish to +100 all bullish, of the lines that lean either way):")
    for sid, t in tallies.items():
        if sid == "cboe":
            continue
        line = (f"- {sid} ({BY_ID[sid]['name']}): {t['items']} items, {t['bullish']} bullish, {t['bearish']} bearish, "
                f"{t['neutral']} neither; lean {t['lean']}; calls mentioned {t['calls']}, puts {t['puts']}")
        if t.get("tagged_bull") or t.get("tagged_bear"):
            line += f"; authors' own tags {t['tagged_bull']} Bullish, {t['tagged_bear']} Bearish"
        if t.get("tickers"):
            line += "; tickers " + ", ".join(f"{s} {n}" for s, n in t["tickers"][:8])
        out.append(line)
    out.append(f"Overall crowd lean (news left out, WSB and the Facebook group count double): {ov.get('lean')}.")
    out.append("")
    for sid, lines in texts.items():
        out.append(f"=== {sid}: {BY_ID[sid]['name']}" + (f" ({notes[sid]})" if notes.get(sid) else "") + " ===")
        out += [f"- {x}" for x in lines]
        out.append("")
    return "\n".join(out)


class SummaryError(Exception):
    pass


def ask_claude(client: Any, model: str, effort: str, text: str) -> tuple[dict, dict, str]:
    """Claude's answer, its token usage and the model that answered."""
    import anthropic

    try:
        resp = client.beta.messages.create(
            model=model, max_tokens=16000,
            system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": text}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": SCHEMA}},
            betas=[FALLBACK_BETA], fallbacks="default",
        )
    except anthropic.AuthenticationError:
        raise SummaryError("Anthropic refused the API key (ANTHROPIC_API_KEY in .env).") from None
    except anthropic.BadRequestError as e:
        if "credit balance" in str(e.message).lower():
            raise SummaryError("Your Anthropic account has no API credit; add some at platform.claude.com.") from None
        raise SummaryError(f"Claude API error 400: {e.message}") from None
    except anthropic.APIStatusError as e:
        raise SummaryError(f"Claude API error {e.status_code}: {e.message}") from None
    except anthropic.APIConnectionError:
        raise SummaryError("Claude unreachable (network)") from None
    if resp.stop_reason != "end_turn":
        raise SummaryError(f"Claude stopped early ({resp.stop_reason})")
    usage = resp.usage
    used = {k: int(getattr(usage, k, 0) or 0) for k in
            ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}
    raw = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
    try:
        answer = json.loads(raw)
    except ValueError:
        raise SummaryError("Claude's answer wasn't valid JSON") from None
    return answer, used, str(getattr(resp, "model", model))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower().strip("\"'“”‘’ ")


PCT = re.compile(r"(\d+(?:\.\d+)?)\s?%")


def _keep_true_numbers(text: str, data: str) -> tuple[str, int]:
    """The text without any sentence that gives a percentage the data doesn't have."""
    kept, dropped = [], 0
    for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
        if any(m not in data for m in PCT.findall(sent)):
            dropped += 1
            continue
        kept.append(sent)
    return " ".join(kept), dropped


def check(answer: dict, texts: dict[str, list[str]], data: str) -> tuple[dict, int]:
    """Claude's answer with anything untrue to its data removed, and how many things were removed."""
    dropped = 0
    corpus = _norm("\n".join(x for lines in texts.values() for x in lines))
    out = dict(answer)
    for key in ("headline", "summary", "calls_vs_puts", "contrarian"):
        out[key], n = _keep_true_numbers(str(answer.get(key) or ""), data)
        dropped += n
    psych = []
    for p in answer.get("psychology") or []:
        p = dict(p)
        q = _norm(str(p.get("quote") or ""))
        if q and (len(q) > 220 or q not in corpus):
            p["quote"] = ""
            dropped += 1
        if p.get("source") not in texts:
            p["source"] = ""
        p["text"], n = _keep_true_numbers(str(p.get("text") or ""), data)
        dropped += n
        psych.append(p)
    out["psychology"] = psych[:6]
    srcs = []
    for s in answer.get("sources") or []:
        if s.get("source") in texts:
            srcs.append(s)
        else:
            dropped += 1
    out["sources"] = srcs
    themes = []
    for t in (answer.get("themes") or [])[:5]:
        t = dict(t)
        t["text"], n = _keep_true_numbers(str(t.get("text") or ""), data)
        dropped += n
        themes.append(t)
    out["themes"] = themes
    return out, dropped


# ---- one read ------------------------------------------------------------------------------------------------------


def _env(root: Path, name: str) -> str:
    """A value from .env as it is now (so keys added after start-up count), else the environment."""
    try:
        for line in (root / ".env").read_text().splitlines():
            k, _, v = line.strip().partition("=")
            if k.strip() == name:
                v = v.strip().strip('"').strip("'")
                if v:
                    return v
    except OSError:
        pass
    return os.environ.get(name, "")


def read_all(cfg: Any, root: Path, store: Store, now: datetime | None = None, http: Any = None,
             claude: Any = None, sleep: Callable[[float], None] = _time.sleep, muse_imap: Any = None) -> dict:
    """One read of every source, the counts, Claude's summary; saved to logs/psychology/ and returned."""
    import httpx

    from .coach import cost

    pc = cfg.psychology
    et = ZoneInfo("America/New_York")
    now = (now or datetime.now(timezone.utc)).astimezone(et)
    started = _time.monotonic()
    own_http = http is None
    http = http or httpx.Client(follow_redirects=True)
    items: list[Item] = []
    status: dict[str, dict] = {}
    cboe_rows: list[dict] = []

    def step(text: str) -> None:
        store.set_status(running=True, started=now.isoformat(), step=text)

    try:
        step("Reading StockTwits")
        try:
            got, note, _ = stocktwits(http, pc.stocktwits_symbols, pc.stocktwits_pages)
            items += got
            status["stocktwits"] = {"state": "ok", "note": note}
        except Exception as e:  # one source failing never stops the others
            status["stocktwits"] = {"state": "error", "note": f"couldn't read: {e}"}

        step("Reading Cboe put/call ratios")
        try:
            cboe_rows, note, _ = cboe(http, now.date())
            status["cboe"] = {"state": "ok", "note": note}
        except Exception as e:
            status["cboe"] = {"state": "error", "note": f"couldn't read: {e}"}

        for sid in ("yahoo", "benzinga"):
            step(f"Reading {BY_ID[sid]['name']}")
            try:
                got, note, _ = rss(http, sid, BY_ID[sid]["feed"])
                items += got
                status[sid] = {"state": "ok", "note": f"{note}. {BY_ID[sid]['note']}"}
            except Exception as e:
                status[sid] = {"state": "error", "note": f"couldn't read: {e}"}

        cid, secret = _env(root, "REDDIT_CLIENT_ID"), _env(root, "REDDIT_CLIENT_SECRET")
        reddit = Reddit(http, cid, secret, _env(root, "REDDIT_USERNAME"), pc.reddit_max_requests, sleep) \
            if cid and secret else None
        for s in SOURCES:
            if s["kind"] != "reddit":
                continue
            if not reddit:
                status[s["id"]] = {"state": "needs_keys", "note": "Reddit blocks reading without API keys "
                                   "(REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET in .env). Paste a thread into the paste box meanwhile."}
                continue
            step(f"Reading {s['name']} (posts and comments)")
            try:
                got, note = reddit.subreddit(s["id"], s["sub"], pc.reddit_posts * (2 if s["weight"] >= 2 else 1))
                items += got
                status[s["id"]] = {"state": "ok", "note": note}
            except Exception as e:
                status[s["id"]] = {"state": "error", "note": f"couldn't read: {e}"}

        step("Reading Muse's emailed digest")
        muse_info, muse_posts = muse_read(root, now, muse_imap, store.dir)
        for sid, n in Counter(it.source for it in muse_posts).items():
            when = muse_info["at_et"]
            if sid == "muse":
                continue
            if status.get(sid, {}).get("state") in ("needs_keys", "error"):
                status[sid] = {"state": "muse", "note": f"{n:,} posts from Muse's email of {when} ET (Muse read them; "
                               "paperbot can't check them against Reddit). " + status[sid]["note"]}
            else:
                status.setdefault(sid, {"state": "ok", "note": ""})["note"] += f" Plus {n:,} posts via Muse ({when} ET)."
        items += muse_posts
        status["muse"] = muse_info["status"]

        pastes = fresh_pastes(store.pastes(), now, pc.paste_hours)
        pasted: Counter = Counter()
        for p in pastes:
            for line in paste_lines(p["text"]):
                items.append(Item(p["source"], "pasted line", line))
                pasted[p["source"]] += 1
        for s in SOURCES:
            sid = s["id"]
            if s["kind"] == "paste":
                n = sum(1 for p in pastes if p["source"] == sid)
                note = s.get("note") or (FB_PAGE_NOTE if sid.startswith("fb_") else "Paste anything else here.")
                status[sid] = {"state": "pasted" if n else "paste", "note": (
                    f"{pasted[sid]:,} lines from {n} paste{'s' if n != 1 else ''} of the last {pc.paste_hours} h. "
                    if n else "") + note}
            elif pasted[sid] and sid in status:
                status[sid]["note"] += f" Plus {pasted[sid]:,} pasted lines."
                if status[sid]["state"] == "needs_keys":
                    status[sid]["state"] = "pasted"

        tallies: dict[str, dict] = {}
        tl: dict[str, Tally] = {}
        for it in items:
            tl.setdefault(it.source, Tally()).add(it)
        for s in SOURCES:
            if s["id"] in tl:
                tallies[s["id"]] = tl[s["id"]].to_json()
        every = Tally()
        for it in items:
            if it.source not in NEWS:
                every.add(it)
        ov = overall(tallies)
        ov["tickers"] = every.tickers.most_common(15)

        result: dict = {"at": now.isoformat(), "items": len(items), "status": status, "tallies": tallies, "muse": {
                            k: muse_info[k] for k in ("at", "at_et", "posts", "summary", "skipped")},
                        "overall": ov, "cboe": cboe_rows, "summary": None, "summary_error": None, "dropped": 0,
                        "model": None, "usd": 0.0, "tokens": None}
        crowd = [i for i in items if i.source not in NEWS]
        if not crowd:
            result["summary_error"] = "Nothing from the crowd to read this time (see Sources)."
        elif not _env(root, "ANTHROPIC_API_KEY"):
            result["summary_error"] = "Add ANTHROPIC_API_KEY to .env for Claude's summary; the counts are below."
        else:
            step("Claude is reading what the crowd wrote")
            texts = sample(items)
            notes = {sid: v["note"] for sid, v in status.items()}
            text = prompt(now, tallies, ov, cboe_rows, texts, notes)
            if muse_info["summary"]:  # second-hand: shown to Claude as Muse's view, never as the crowd's own words
                text += ("\n=== Muse's own summary of what it read (an AI's summary, second-hand; not the crowd's words, "
                         "never quote it as theirs) ===\n" + muse_info["summary"] + "\n")
            try:
                if claude is None:
                    import anthropic

                    os.environ["ANTHROPIC_API_KEY"] = _env(root, "ANTHROPIC_API_KEY")
                    claude = anthropic.Anthropic()
                answer, used, model = ask_claude(claude, pc.model, pc.effort, text)
                result["summary"], result["dropped"] = check(answer, texts, text)
                result["model"], result["tokens"] = model, used
                result["usd"] = round(cost(pc.model, used), 4)
                result["sampled"] = sum(len(v) for v in texts.values())
            except SummaryError as e:
                result["summary_error"] = str(e)
        result["took_s"] = round(_time.monotonic() - started, 1)
        store.save(result)
        store.set_status(running=False, finished=datetime.now(timezone.utc).isoformat())
        return result
    except Exception as e:
        store.set_status(running=False, error=f"The read failed: {e!r}", finished=datetime.now(timezone.utc).isoformat())
        raise
    finally:
        if own_http:
            http.close()


def muse_source(name: str) -> str:
    """Which source a line of Muse's digest belongs to: a listed subreddit (r/wallstreetbets, wallstreetbets, WSB) or
    "muse" for the rest."""
    k = re.sub(r"^/?r/", "", name.strip().lower()).strip(" *_:")
    if k == "wsb":
        return "wsb"
    for s in SOURCES:
        if s["kind"] == "reddit" and k in (s["sub"].lower(), s["name"].lower()):
            return s["id"]
    return "muse"


def muse_read(root: Path, now: datetime, imap: Any = None, folder: Path | None = None) -> tuple[dict, list[Item]]:
    """The newest Muse digest (paperbot/musemail.py) as items, and what the page says about it: the one a Claude task
    saved through the Gmail connector (logs/psychology/muse-digest.json), or, with MUSE_EMAIL and
    MUSE_EMAIL_APP_PASSWORD in .env, the mailbox read over IMAP; the newer of the two."""
    from . import musemail

    info: dict = {"at": None, "at_et": None, "posts": 0, "summary": "", "skipped": 0}
    got = musemail.saved(folder, now) if folder else None
    user, password = _env(root, "MUSE_EMAIL"), _env(root, "MUSE_EMAIL_APP_PASSWORD")
    if user and password:
        try:
            kw = {"imap": imap} if imap else {}
            mail = musemail.latest(_env(root, "MUSE_IMAP_HOST") or "imap.gmail.com", user, password, now,
                                   _env(root, "MUSE_FROM"), **kw)
            if mail and (got is None or mail["at"] > got["at"]):
                got = mail
        except Exception as e:  # never stops the rest of the read
            if got is None:
                info["status"] = {"state": "error", "note": f"Couldn't read the mailbox: {e}"}
                return info, []
    elif got is None and not (folder and (folder / musemail.FILE).exists()):
        info["status"] = {"state": "setup", "note": "Not set up yet: a Claude task with the Gmail connector saves "
                          "Muse's digest here at 7:55 AM and 7:55 PM Central (or put MUSE_EMAIL and "
                          "MUSE_EMAIL_APP_PASSWORD in .env for paperbot to read the mailbox itself)."}
        return info, []
    if not got:
        info["status"] = {"state": "none", "note": f"No \"{musemail.SUBJECT}\" email from Muse in the last "
                          f"{musemail.HOURS} h (it sends at 7:45 AM and 7:45 PM Central on weekdays)."}
        return info, []
    posts, summary, skipped = musemail.parse(got["body"])
    at = got["at"].astimezone(ZoneInfo("America/New_York"))
    info.update(at=at.isoformat(), at_et=f"{at:%a %H:%M}", posts=len(posts), summary=summary, skipped=skipped)
    items = [Item(muse_source(p.source), "post via Muse", p.text) for p in posts]
    other = sum(1 for i in items if i.source == "muse")
    info["status"] = {"state": "ok" if posts else "none", "note": (
        f"{len(posts):,} posts in Muse's email of {info['at_et']} ET, {other:,} of them from sources not listed above"
        + (f"; {skipped} other lines left out" if skipped else "") + ". Muse read them; paperbot can't check them "
        "against Reddit or X." if posts else f"Muse's email of {info['at_et']} ET had no lines in the "
        "\"source | time | text | link\" form.")}
    return info, items


_RUNNING = threading.Lock()


def running() -> bool:
    return _RUNNING.locked()


def start(cfg: Any, root: Path, store: Store, **kw: Any) -> bool:
    """A read in its own thread, unless one is already going. False if one is."""
    if not _RUNNING.acquire(blocking=False):
        return False
    store.set_status(running=True, started=datetime.now(timezone.utc).isoformat(), step="Starting")

    def go() -> None:
        try:
            read_all(cfg, root, store, **kw)
        except Exception as e:  # already in status.json; nothing here may stop the page
            print(f"market psychology read failed: {e!r}", flush=True)
        finally:
            _RUNNING.release()

    threading.Thread(target=go, daemon=True, name="psychology").start()
    return True


def failed_recently(store: Store, now: datetime, minutes: int = 30) -> bool:
    """The last read failed outright less than `minutes` ago (so the schedule doesn't retry every minute)."""
    st = store.status()
    if not st.get("error") or not st.get("finished"):
        return False
    try:
        return now - datetime.fromisoformat(st["finished"]) < timedelta(minutes=minutes)
    except (TypeError, ValueError):
        return False


def view(store: Store, cfg: Any, now: datetime) -> dict:
    """What the page shows: the latest read, its progress, the history, pastes (without their text) and the sources."""
    pc = cfg.psychology
    tz = ZoneInfo(pc.timezone)
    pastes = store.pastes()
    fresh = {p["id"] for p in fresh_pastes(pastes, now, pc.paste_hours)}
    return {
        "latest": store.latest(), "status": {**store.status(), "running": running()}, "history": store.history(),
        "pastes": [{**{k: v for k, v in p.items() if k != "text"}, "counts": p["id"] in fresh,
                    "preview": _flat(p["text"])[:160]} for p in reversed(pastes)],
        "sources": [{k: s[k] for k in ("id", "name", "kind", "url", "weight")} for s in SOURCES],
        "enabled": pc.enabled, "next": next_slot(now, pc.at, tz).isoformat() if pc.enabled else None,
        "times": [t.strftime("%H:%M") for t in pc.at], "timezone": pc.timezone, "paste_hours": pc.paste_hours,
        "model": pc.model,
    }
