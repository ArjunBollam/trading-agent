"""AI signal check (the AI desk tab): every label the Charts tab puts on closed candles, checked by a free AI against
the candles' own numbers, as a second opinion beside the code audit (signal_audit.py, the Audit tab).

What is checked, per symbol and interval (1m, 5m, 1h, 4h, 1D), exactly as chartdata.build draws it for the Charts tab:
candlestick patterns, QQE crosses, S/R breaks, smart-money BOS/CHoCH, the break and retest marks on drawn lines, and
the line keeper's trend lines themselves (through their two swing points, nothing closed through them in between,
where they first broke).

How: code builds each label's claim and its evidence (the candles around it as numbers, and numbers code works out:
the level, the line's price on a candle, the smoothed RSI and QQE line). The AI says which comparisons the label's
definition needs ("close < level", "lower wick >= 2 x body") and what it expects; code works each comparison out from
the evidence, and the verdict is code's. Why: the free models slip on arithmetic (on 12-14 one called 733.00 >= 749.60
and 701.80 > 702.06). A test naming a number that isn't in the evidence makes the answer "AI misread"; when the AI's
own verdict and its tests disagree, the row says so. The AI's reason (the rule it used) is shown as its own words.

AI, in the owner's order: OpenAI (ChatGPT, OPENAI_API_KEY, billed per token), then Groq's free models (GROQ_API_KEY),
then Gemini last (GEMINI_API_KEY), each until it is used up. At most DAILY_CALLS answers and DAILY_TOKENS tokens a day,
so the paper bot's and the AI read's free allowance is left and OpenAI's bill is bounded. Information only.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time as clock
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable

from . import chartdata
from .charting import parse_interval
from .features import Bar
from .formations import CANDLES
from .qqe import qqe_lines
from .trendlines import line_from_json

TFS = ("1m", "5m", "1h", "4h", "1D")
LOOKBACK = {"1m": 1, "5m": 1, "1h": 3, "4h": 10, "1D": 30}  # sessions (days for 1D) of labels to check
BATCH = 12  # labels per AI answer (about 4,000 tokens in, 3,500 out with Qwen)
DAILY_CALLS = 60
DAILY_TOKENS = 200_000
GAP_SECONDS = 20  # between two answers: Groq's free tier takes about 8,000 tokens a minute
EVERY_MINUTES = 5
# not the paper bot's first model (openai/gpt-oss-120b). Qwen first: on 12-14 it wrote the tests a label needs more
# often (marubozu, belt hold, BOS); gpt-oss-20b called everything "unsure" until the sizes were printed
GROQ_MODELS = ("qwen/qwen3.8-27b", "openai/gpt-oss-20b")
ORDER = {"1D": 0, "4h": 1, "1h": 2, "5m": 3, "1m": 4}  # bigger charts first: fewer labels, and they last longer
# 12-14: gemini-3.8-flash wrote complete, right-way-round tests for all 12 sample labels (Qwen reversed some);
# gemini-2.5-flash answered 404 (retired). The alias is the fallback if 3.8 is retired too
GEMINI_MODELS = ("gemini-3.8-flash", "gemini-flash-latest")
OPENAI_URL = "https://api.openai.com/v1"
# both on the owner's OpenAI model list on 12-14 (gpt-5-mini isn't); a name OpenAI drops (404) moves on to the next.
# OPENAI_MODEL in .env overrides. Not yet tried on labels: the account had no API credit ("credit_balance_exhausted")
OPENAI_MODELS = ("gpt-5.4-mini", "gpt-4.1-mini")
CENT = 0.011
SESSIONS = {"1m": 2, "5m": 3, "1h": 15, "4h": 40, "1D": 1}  # how much each chart loads (1D: years)
KEEPER = re.compile(r"^auto\d+[mh]-([du])")
lock = threading.Lock()

SYSTEM = """You check labels drawn on a stock chart. Each item gives a label's claim and its evidence: candles as
time open high low close volume, and numbers worked out by code (a level, a line's price on a candle, the smoothed RSI
and the QQE line). Your job is to say what the claim requires, as tests on those numbers; code then works out each
test. For each item:
- tests: every comparison the claim needs to be true, each as {"a_t": a candle time as written, "a": a field, "op":
  ">", ">=", "<", "<=" or "=", "k": a multiplier (1 if none), "b_t": a time, "b": a field, or "num" to compare with the
  number in "num"}; a test means a  op  k x b. Fields: o h l c v (the candle's prices and volume), body (|close-open|),
  upper (upper wick: high minus the higher of open and close), lower (lower wick: the lower of open and close minus
  low), range (high-low), level, line, rsi, qqe (use the time written beside them; a level written with "-" has
  a_t "-"). "=" means equal to the cent. For a candlestick pattern use its usual textbook rule (say a hammer's lower
  wick at least twice its body and its upper wick no bigger than its body) and the candles shown.
  osc is code's volume oscillator (%), with the time beside it.
- Write a test for every part of the claim that the numbers shown can check: they are there for that. "unsure" only
  when a part has no numbers at all (say which in the reason); still give the tests for the other parts.
- verdict: valid if you expect every test to hold, invalid if not. Never invent a number or a time.
- reason: under 160 characters, the rule you used.
Answer one check per item id, in JSON."""

FIELDS = ["o", "h", "l", "c", "v", "body", "upper", "lower", "range", "level", "line", "rsi", "qqe", "osc"]
OPS = {">": lambda a, b: a > b + 1e-9, ">=": lambda a, b: a >= b - 0.005, "<": lambda a, b: a < b - 1e-9,
       "<=": lambda a, b: a <= b + 0.005, "=": lambda a, b: abs(a - b) <= 0.0101}
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["checks"],
    "properties": {"checks": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "verdict", "reason", "tests"],
        "properties": {
            "id": {"type": "string"},
            "verdict": {"type": "string", "enum": ["valid", "invalid", "unsure"]},
            "reason": {"type": "string"},
            "tests": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["a_t", "a", "op", "k", "b_t", "b", "num"],
                "properties": {"a_t": {"type": "string"}, "a": {"type": "string", "enum": FIELDS},
                               "op": {"type": "string", "enum": list(OPS)}, "k": {"type": "number"},
                               "b_t": {"type": "string"}, "b": {"type": "string", "enum": [*FIELDS, "num"]},
                               "num": {"type": "number"}}}}}}}},
}


REVIEW = """Code worked out the tests you wrote for these chart labels, and some failed: each is shown with its
numbers. For each item look at the claim's words again. Keep a failed test only if the claim really requires that
comparison. Replace a test that doesn't say what the claim says: the wrong direction (the claim says "below" and the
test says ">="), the wrong candle, a strict "<" or ">" where the claim allows equal, a number compared with itself, or
a rule the claim doesn't state. Answer each item's full list of tests again (the same form as before), and in "note"
what you changed, under 120 characters."""

REVIEW_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["reviews"],
    "properties": {"reviews": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "note", "tests"],
        "properties": {"id": {"type": "string"}, "note": {"type": "string"},
                       "tests": SCHEMA["properties"]["checks"]["items"]["properties"]["tests"]}}}},
}


def _shown(t: dict) -> str:
    b = t["num"] if t["b"] == "num" else f"{t['b_t']} {t['b']}"
    vals = "a number not in the evidence" if t["a_value"] is None or t["b_value"] is None else f"{t['a_value']:.2f} vs {t['b_value']:.2f}"
    return f"{t['a_t']} {t['a']} {t['op']} {t['k']} x {b}: {vals}: {'holds' if t['holds'] else 'fails'}"


@dataclass
class Item:
    id: str  # symbol|tf|source|kind|side|candle epoch: one label
    symbol: str
    tf: str
    source: str  # cdl | qqe | sr | smc | stage | line
    label: str  # as the chart names it
    t: float  # the candle it's on (epoch seconds)
    claim: str
    rows: list[tuple[str, float, float, float, float, float]] = field(default_factory=list)  # (time, o, h, l, c, v)
    facts: dict[str, list[tuple[str, float]]] = field(default_factory=dict)  # field -> [(time or "-", value)]

    def text(self) -> str:
        out = [f"id {self.id}", f"label: {self.tf} {self.symbol} {self.label}", f"claim: {self.claim}",
               "candles (time: o h l c v | body upper lower range):"]
        out += [f"  {t}: {o:.2f} {h:.2f} {lo:.2f} {c:.2f} {v:.0f} | {abs(c - o):.2f} {h - max(o, c):.2f} {min(o, c) - lo:.2f} {h - lo:.2f}"
                for t, o, h, lo, c, v in self.rows]
        for k, xs in self.facts.items():
            out.append(f"{k}: " + "; ".join(f"{t} {v:.2f}" for t, v in xs))
        return "\n".join(out)

    def numbers(self) -> dict[tuple[str, str], float]:
        """{(time, field): value}: the candles' prices and volume, their body, wicks and range, and code's numbers."""
        out: dict[tuple[str, str], float] = {}
        for t, o, h, lo, c, v in self.rows:
            out.update({(t, "o"): o, (t, "h"): h, (t, "l"): lo, (t, "c"): c, (t, "v"): v, (t, "body"): abs(c - o),
                        (t, "upper"): h - max(o, c), (t, "lower"): min(o, c) - lo, (t, "range"): h - lo})
        for k, xs in self.facts.items():
            for t, v in xs:
                out[(t, k)] = v
        return out


def _span(tf: str) -> timedelta:
    iv = parse_interval(tf)
    return timedelta(days=1) if iv.unit in "DWM" else timedelta(minutes=int(iv.size) * (60 if iv.unit == "h" else 1))


def _when(t: float, tf: str, tz) -> str:
    d = datetime.fromtimestamp(t, tz)
    return d.strftime("%b %d") if tf == "1D" else d.strftime("%b %d %H:%M") if tf in ("1h", "4h") else d.strftime("%H:%M")


def collect(market, sc, tz, symbol: str, tf: str, now: datetime, drawings: list[dict]) -> list[Item]:
    """Every label the Charts tab draws on this symbol and interval's closed candles of the last LOOKBACK sessions."""
    req = chartdata.ChartRequest(symbol=symbol, tf=tf, type="candles", ext=False, session="rth", sessions=SESSIONS[tf],
                                 overlays={"qqe": True, "sr": True, "smc": True, "candles": True})
    mine = [d for d in drawings if d.get("tf") == tf]
    data = chartdata.build(market, sc, tz, req, now, mine)
    span = _span(tf)
    bars = [Bar(datetime.fromtimestamp(b[0], tz), b[1], b[2], b[3], b[4], b[5]) for b in data["bars"]]
    bars = [b for b in bars if b.t + span <= now] if tf != "1D" else [b for b in bars if b.t.date() < now.date() or now.time() >= time(16)]
    if not bars:
        return []
    at = {int(b.t.timestamp()): i for i, b in enumerate(bars)}
    days = sorted({b.t.date() for b in bars})
    first = days[-LOOKBACK[tf]] if len(days) >= LOOKBACK[tf] else days[0]
    since = datetime.combine(first, time(0), tzinfo=tz).timestamp()
    last = bars[-1].t.date()

    def W(t: float) -> str:  # a candle's time as the AI sees it: today's by the clock, earlier days' with their date
        d = datetime.fromtimestamp(t, tz)
        return d.strftime("%H:%M") if tf in ("1m", "5m") and d.date() == last else _when(t, tf, tz) if tf not in ("1m", "5m") else d.strftime("%b %d %H:%M")

    def rows(i0: int, i1: int) -> list[tuple]:
        return [(W(bars[k].t.timestamp()), bars[k].o, bars[k].h, bars[k].l, bars[k].c, bars[k].v)
                for k in range(max(0, i0), min(len(bars), i1 + 1))]

    def item(source: str, kind: str, side: str, t: float, label: str, claim: str, r: list, facts=None) -> Item:
        return Item(f"{symbol}|{tf}|{source}|{kind}|{side}|{int(t)}", symbol, tf, source, label, t, claim, r, facts or {})

    out: list[Item] = []
    ov = data.get("overlays") or {}
    for c in ov.get("candles") or []:
        i = at.get(int(c["t"]))
        if i is None or c["t"] < since:
            continue
        n = CANDLES.get(c["kind"], (c.get("name"), ""))[0]
        out.append(item("cdl", c["kind"], c["side"], c["t"], n,
                        f"the {W(c['t'])} candle (with the ones before it) is a {n} ({'bullish' if c['side'] == 'long' else 'bearish'}): {c.get('text', '')}",
                        rows(i - 5, i)))
    lines = qqe_lines([b.c for b in bars], sc.qqe_rsi_period, sc.qqe_smoothing, sc.qqe_factor)
    for q in ov.get("qqe") or []:
        i = at.get(int(q["t"]))
        if i is None or q["t"] < since or i not in lines or (i - 1) not in lines:
            continue
        up = q["side"] == "long"
        (r0, l0), (r1, l1) = lines[i - 1], lines[i]
        out.append(item("qqe", "", q["side"], q["t"], f"QQE {'Long' if up else 'Short'}",
                        f"the smoothed RSI crossed {'above' if up else 'below'} its QQE line on the {W(q['t'])} candle: "
                        f"it was {'at or below' if up else 'at or above'} the line on the candle before and is "
                        f"{'above' if up else 'below'} it on this one",
                        rows(i - 1, i), {"rsi": [(W(bars[i - 1].t.timestamp()), r0), (W(bars[i].t.timestamp()), r1)],
                                         "qqe": [(W(bars[i - 1].t.timestamp()), l0), (W(bars[i].t.timestamp()), l1)]}))
    sr = ov.get("sr") or {}
    steps = sorted(sr.get("levels") or [], key=lambda x: x[0])

    def level_at(t: float, up: bool) -> float | None:
        got = None
        for row in steps:
            if row[0] <= t:
                got = row[1] if up else row[2]
        return got

    for b in sr.get("breaks") or []:
        i = at.get(int(b["t"]))
        if i is None or i == 0 or b["t"] < since:
            continue
        up = b["side"] == "long"
        lv, lv0 = b["level"], level_at(bars[i - 1].t.timestamp(), up)
        how = (f"its {'lower' if up else 'upper'} wick (from the open) longer than its body" if b["kind"] == "wick" else
               f"volume picking up: code's volume oscillator (osc) over {sc.sr_volume:g}%")
        facts = {"level": [(W(b["t"]), lv)] + ([(W(bars[i - 1].t.timestamp()), lv0)] if lv0 is not None else []),
                 **({"osc": [(W(b["t"]), float(b["vol"]))]} if b["kind"] != "wick" else {})}
        out.append(item("sr", b["kind"], b["side"], b["t"], f"S/R {'break up' if up else 'break down'} ({b['kind']})",
                        f"the {W(b['t'])} candle closed {'above' if up else 'below'} the pivot {'resistance' if up else 'support'} "
                        f"{lv:.2f} after the candle before closed {'at or below' if up else 'at or above'} it, with {how}",
                        rows(i - 1, i), facts))
    for s in (ov.get("smc") or {}).get("structure") or []:
        i, p = at.get(int(s["t"])), at.get(int(s["from"]))
        if i is None or p is None or s["t"] < since:
            continue
        up = s["side"] == "long"
        near = max(range(p + 1, i), key=lambda k: bars[k].c if up else -bars[k].c, default=None)
        out.append(item("smc", f"{'internal' if s.get('internal') else 'swing'} {s['kind']}", s["side"], s["t"],
                        f"{s['kind']} {'up' if up else 'down'}{' (internal)' if s.get('internal') else ''}",
                        f"the swing {'high' if up else 'low'} {s['level']:.2f} of the {W(s['from'])} candle was closed "
                        f"{'above' if up else 'below'} by the {W(s['t'])} candle, the first close beyond it"
                        + (f" (the {'highest' if up else 'lowest'} close between them is the {W(bars[near].t.timestamp())} candle's)" if near is not None else ""),
                        [x for j in sorted({p, i - 1, i, *([near] if near is not None else [])}) for x in rows(j, j)],
                        {"level": [("-", s["level"])]}))
    for lid, stages in (data.get("line_stages") or {}).items():
        for x in stages:
            i = at.get(int(x["x"]))
            if i is None or x["x"] < since:
                continue
            name = {"broken": f"Break {'up' if x['side'] == 'up' else 'down'}", "confirmed": "Retest held", "failed": "Retest failed"}[x["stage"]]
            out.append(item("stage", f"{x['stage']}:{lid}", x["side"], x["x"], name, x["text"], rows(i - 1, i),
                            {"line": [(W(x["x"]), x["line"])]}))
    for d in mine:
        m = KEEPER.match(str(d.get("id", "")))
        if not m or d.get("kind") != "trend":
            continue
        try:
            ln = line_from_json(d, tz)
        except ValueError:
            continue
        i1, i2 = at.get(int(d["t1"])), at.get(int(d["t2"]))
        if i1 is None or i2 is None or (d["t2"] < since and not d.get("broke")):
            continue  # its points are older than this chart's candles, or it's an old unbroken line
        down = m[1] == "d"
        keep, line = {i1, i2}, []
        worst = None
        for k in range(i1 + 1, i2):  # the close nearest the line (or through it) between its two points
            v = ln.price_at(bars[k].t)
            if v is not None:
                gap = (bars[k].c - v) if down else (v - bars[k].c)
                if worst is None or gap > worst[0]:
                    worst = (gap, k, v)
        claim = (f"{d.get('name') or 'trend line'}: drawn through the swing {'highs' if down else 'lows'} of the {W(d['t1'])} "
                 f"candle ({d['p1']:.2f}) and the {W(d['t2'])} candle ({d['p2']:.2f}), and no candle between them closed "
                 f"{'above' if down else 'below'} it")
        if worst:
            keep.add(worst[1])
            line.append((W(bars[worst[1]].t.timestamp()), worst[2]))
            claim += f" (the nearest close between them is the {W(bars[worst[1]].t.timestamp())} candle's)"
        k = at.get(int(d["broke"])) if d.get("broke") else None
        if k:
            for j in (k - 1, k):
                v = ln.price_at(bars[j].t)
                if v is not None:
                    keep.add(j)
                    line.append((W(bars[j].t.timestamp()), v))
            claim += (f"; it first broke on the {W(d['broke'])} candle, which closed {'above' if down else 'below'} it "
                      f"after the candle before closed {'below' if down else 'above'} it")
        r = [x for j in sorted(keep) for x in rows(j, j)]
        out.append(item("line", d["id"], "down" if down else "up", d["t2"], f"{tf} {'down' if down else 'up'} line", claim,
                        r, {"line": line} if line else {}))
    return sorted(out, key=lambda x: x.t)


def _value(have: dict, t: str, f: str) -> float | None:
    if (t, f) in have:
        return have[(t, f)]
    if f == "level":  # a level written once with "-" holds for every candle shown
        return have.get(("-", f))
    return None


def check(items: list[Item], answer: dict, reviewed: dict | None = None) -> list[dict]:
    """Each item with code's working of the AI's tests. The AI only says which comparisons the label needs; code looks
    every number up in that item's evidence and works each test out. A test naming a number that isn't there makes the
    answer "AI misread". When the AI's own verdict and its tests disagree, the tests win and the row says so."""
    by = {c.get("id"): c for c in (answer.get("checks") or []) if isinstance(c, dict)}
    out = []
    for it in items:
        c = by.get(it.id)
        row = {"id": it.id, "symbol": it.symbol, "tf": it.tf, "source": it.source, "label": it.label, "t": it.t, "claim": it.claim}
        if not c:
            out.append({**row, "verdict": "no answer", "said": None, "reason": "", "tests": []})
            continue
        have = it.numbers()
        said = c.get("verdict") if c.get("verdict") in ("valid", "invalid", "unsure") else "unsure"
        tests, missing = [], False
        review = (reviewed or {}).get(it.id)
        for x in (review["tests"] if review else c.get("tests") or []):
            a = _value(have, str(x.get("a_t")), str(x.get("a")))
            b = x.get("num") if x.get("b") == "num" else _value(have, str(x.get("b_t")), str(x.get("b")))
            try:
                k = float(x.get("k") if x.get("k") not in (None, 0) else 1)
                b = None if b is None else float(b)
            except (TypeError, ValueError):
                b = None
            op = OPS.get(str(x.get("op")))
            ok = None if a is None or b is None or op is None else bool(op(a, k * b))
            missing |= ok is None
            tests.append({**{k2: x.get(k2) for k2 in ("a_t", "a", "op", "k", "b_t", "b", "num")}, "a_value": a,
                          "b_value": None if b is None else k * b, "holds": ok})
        if said == "unsure" and not tests:
            verdict = "unsure"
        elif missing or not tests:
            verdict = "AI misread"
        else:
            verdict = "valid" if all(t["holds"] for t in tests) else "invalid"
            if said == "unsure":
                verdict = "unsure"
        out.append({**row, "verdict": verdict, "said": said, "reason": str(c.get("reason") or "")[:300], "tests": tests,
                    **({"review": str(review.get("note") or "")[:200]} if review else {})})
    return out


class Audit:
    """logs/desk/ai_audit.json (switches, what's been checked today, today's use) and ai_audit/<day>.jsonl (results)."""

    def __init__(self, log_dir: Path):
        self.folder = Path(log_dir) / "desk"
        self.path = self.folder / "ai_audit.json"

    def load(self) -> dict:
        try:
            d = json.loads(self.path.read_text())
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, d: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1))
        tmp.replace(self.path)

    def settings(self) -> dict:
        s = self.load().get("settings") or {}
        return {"enabled": bool(s.get("enabled", True)), "symbols": [str(x).upper() for x in s.get("symbols", ["SPY"])][:6],
                "tfs": [t for t in s.get("tfs", list(TFS)) if t in TFS] or list(TFS)}

    def set(self, **kw) -> dict:
        with lock:
            d = self.load()
            s = self.settings()
            if "enabled" in kw:
                s["enabled"] = bool(kw["enabled"])
            if "symbols" in kw:
                s["symbols"] = [str(x).strip().upper() for x in kw["symbols"] if str(x).strip()][:6] or ["SPY"]
            if "tfs" in kw:
                s["tfs"] = [t for t in kw["tfs"] if t in TFS] or list(TFS)
            d["settings"] = s
            self.save(d)
        return s

    def day(self, today: date) -> dict:
        d = self.load()
        u = d.get("use") or {}
        if u.get("day") != today.isoformat():
            u = {"day": today.isoformat(), "calls": 0, "tokens": 0, "seen": []}
        return u

    def results(self, today: date, n: int = 400) -> list[dict]:
        try:
            lines = (self.folder / "ai_audit" / f"{today.isoformat()}.jsonl").read_text().splitlines()[-n:]
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out

    def _record(self, today: date, rows: list[dict]) -> None:
        f = self.folder / "ai_audit" / f"{today.isoformat()}.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")

    def run(self, items: list[Item], ask: Callable[[str, dict, str], object], today: date, sleep=clock.sleep,
            progress: Callable[[str], None] | None = None) -> dict:
        """Check the items not checked today, newest first, in batches, within today's allowance."""
        with lock:
            use = self.day(today)
            seen = set(use.get("seen") or [])
        todo = [x for x in reversed(items) if x.id not in seen]
        done = {"checked": 0, "calls": 0, "left": len(todo), "stopped": None}
        total, n = len(todo), 0
        while todo:  # labels with no answer go back on the end of the queue, once
            with lock:
                use = self.day(today)
            if use["calls"] >= DAILY_CALLS or use["tokens"] >= DAILY_TOKENS:
                done["stopped"] = f"today's allowance for the AI check is used ({use['calls']} answers, {use['tokens']:,} tokens)"
                break
            batch, todo = todo[:BATCH], todo[BATCH:]
            n += len(batch)
            if progress:
                progress(f"asking the AI about {len(batch)} labels ({min(n, total)} of {total})")
            try:
                a = ask(SYSTEM, SCHEMA, "\n\n".join(x.text() for x in batch))
            except Exception as e:  # noqa: BLE001 - the AI being down must not stop the page
                done["stopped"] = str(e)
                todo = batch + todo
                break
            rows = check(batch, a.data)
            spent, calls = int(a.tokens or 0), 1
            failed = [r for r in rows if r["verdict"] == "invalid"]
            if failed and use["calls"] + 1 < DAILY_CALLS:  # a second look at what failed: is the test what the claim says?
                if progress:
                    progress(f"asking the AI to look again at {len(failed)} that failed")
                byid = {x.id: x for x in batch}
                text = "\n\n".join(byid[r["id"]].text() + "\nyour tests, as code worked them out:\n" +
                                    "\n".join("  " + _shown(t) for t in r["tests"]) for r in failed)
                try:
                    sleep(GAP_SECONDS)
                    b = ask(REVIEW, REVIEW_SCHEMA, text)
                    spent, calls = spent + int(b.tokens or 0), 2
                    again = {x.get("id"): x for x in (b.data.get("reviews") or []) if isinstance(x, dict) and x.get("tests")}
                    redo = {r["id"] for r in failed if r["id"] in again}
                    if redo:
                        fixed = {r["id"]: r for r in check([byid[i] for i in redo], a.data, again)}
                        rows = [fixed.get(r["id"], r) for r in rows]
                except Exception:  # noqa: BLE001 - the first answer stands
                    pass
            missed = [byid_x for byid_x in batch if byid_x.id in {r["id"] for r in rows if r["verdict"] == "no answer"}]
            if missed and not getattr(missed[0], "_retried", False):
                for x in missed:
                    x._retried = True  # once
                todo += missed
                rows = [r for r in rows if r["verdict"] != "no answer"]
            for r in rows:
                r.update({"model": a.model, "provider": a.provider, "at": clock.time()})
            self._record(today, rows)
            with lock:
                d = self.load()
                use = self.day(today)
                use["calls"] += calls
                use["tokens"] += spent
                use["seen"] = list(dict.fromkeys([*use.get("seen", []), *(r["id"] for r in rows if r["verdict"] != "no answer")]))[-5000:]
                d["use"] = use
                self.save(d)
            done["checked"] += len(rows)
            done["calls"] += calls
            if todo:
                sleep(GAP_SECONDS)
        done["left"] = len(todo)
        return done


def make_ask(root: Path):
    """The owner's order (2026-12-14): OpenAI (ChatGPT) first, then Groq's free models, then Gemini last, each moving on
    to the next once it is used up, busy, retired or refuses its key. A provider without its key in .env is skipped.
    OpenAI's API is billed per token on the owner's OpenAI account (a ChatGPT subscription doesn't cover it); the
    DAILY_TOKENS cap bounds it."""
    import openai

    from .agents.ask import _openai, _value
    from .coach import CoachError
    from .config import load_dotenv
    from .llm import OPENAI_COMPATIBLE

    load_dotenv(Path(root) / ".env")
    env = lambda name: _value(Path(root) / ".env", name) or os.environ.get(name, "")  # noqa: E731
    chain = []
    gemini = (env("GEMINI_MODEL"),) if env("GEMINI_MODEL") else GEMINI_MODELS
    chatgpt = (env("OPENAI_MODEL"),) if env("OPENAI_MODEL") else OPENAI_MODELS
    for provider, base, key_env, models in (("openai", OPENAI_URL, "OPENAI_API_KEY", chatgpt),
                                            ("groq", OPENAI_COMPATIBLE["groq"].base_url, OPENAI_COMPATIBLE["groq"].key_env, GROQ_MODELS),
                                            ("gemini", OPENAI_COMPATIBLE["gemini"].base_url, OPENAI_COMPATIBLE["gemini"].key_env, gemini)):
        key = env(key_env)
        if key:
            client = openai.OpenAI(base_url=base, api_key=key, timeout=120.0, max_retries=1)
            chain += [(provider, client, m) for m in models]

    def ask(system: str, schema: dict, text: str):
        if not chain:
            raise CoachError("Add an AI key to .env for the AI check: OPENAI_API_KEY, GROQ_API_KEY (console.groq.com) or "
                             "GEMINI_API_KEY (aistudio.google.com).", 600)
        last = None
        passed = STATE.setdefault("passed", {})
        for provider, client, model in chain:
            try:
                got = _openai(client, provider, model, "low", system, schema, text)
                passed.pop(provider, None)
                return got
            except CoachError as e:
                last = e
                t = str(e)
                passed[provider] = t[:160]
                if not (e.spent or "busy" in t or "error 404" in t or "refused the API key" in t or "error 429" in t):
                    raise  # anything else (a bad answer, the network) is reported, not hidden by the next model
        raise last or CoachError("No AI model left to ask today.", 1800)

    return ask


STATE: dict = {"running": False, "progress": "", "last": None}  # the run going now and the last one, for the tab
run_lock = threading.Lock()


def run_symbols(market, sc, tz, log_dir: Path, ask, symbols: list[str], tfs: list[str], now: datetime,
                drawings: Callable[[str], list[dict]], sleep=clock.sleep) -> dict | None:
    """Collect and check the labels of these symbols and intervals (bigger charts first, newest first). None if a run is
    already going."""
    if not run_lock.acquire(blocking=False):
        return None
    STATE.update(running=True, progress="reading the charts", started=clock.time(), symbols=symbols)
    try:
        items, errors = [], []
        for sym in symbols:
            for tf in sorted(tfs, key=lambda t: ORDER.get(t, 9)):
                try:
                    items += collect(market, sc, tz, sym, tf, now, drawings(sym))
                except Exception as e:  # noqa: BLE001 - one chart failing must not stop the rest
                    errors.append(f"{sym} {tf}: {e}")
        items.sort(key=lambda x: (ORDER.get(x.tf, 9), -x.t))
        done = Audit(log_dir).run(list(reversed(items)), ask, now.date(), sleep,
                                  lambda m: STATE.update(progress=m))
        done.update(labels=len(items), errors=errors, at=clock.time(), symbols=symbols)
        STATE["last"] = done
        return done
    finally:
        STATE.update(running=False, progress="")
        run_lock.release()


def regular(now: datetime) -> bool:
    """Regular hours, and five minutes after the close for the last candles."""
    return now.weekday() < 5 and time(9, 31) <= now.time() < time(16, 5)
