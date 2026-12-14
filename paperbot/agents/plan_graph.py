"""The trade-plan graph for the AI desk tab, as a LangGraph state graph:

    planner (AI) -> verify (code) --fails, at most 2 more tries--> planner
                        |
                      finish -> decide (waits for you: Took it / Pass; LangGraph interrupt)

Code lists candidate plans (entry, stop and target from the levels it found) that already pass the price rules; the AI
only picks one of them or no trade, a time limit, and the IDs of the facts for and against. It writes no prose, so everything the card shows is the code's own
text and prices (the project's rule: never show an AI's wording about what a price move means). The checks:
every ID exists; stop, entry and target are in order for the direction; the entry is within one ATR of price; the stop is
at least a quarter ATR away; reward:risk is at least MIN_RR; the time limit fits the mode; at least two facts support the
direction and all of them actually lean that way; every major conflict from the bigger timeframes is cited as against;
and no bigger-timeframe level between entry and target goes unmentioned. A failed answer goes back with the reasons.

Nothing here places an order. "Took it" records that you entered on your own; "Pass" that you didn't.
"""

from __future__ import annotations

import math
import operator
import time as time_
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Annotated, Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from ..coach import CoachError
from ..desk import time_limit_end

ET = ZoneInfo("America/New_York")
MIN_RR = 1.5
MAX_ATTEMPTS = 3  # the first answer and two retries
ENTRY_ATR = 1.0  # the entry level must be within this many trade-timeframe ATRs of price
STOP_ATR = 0.5  # and the stop at least this far from the entry (0.25 until 12-13: the backtest's two tightest stops,
# a quarter ATR away with reward:risk 18-20, were both hit)
MAX_RR = 6.0  # a reward:risk above this only comes from a stop that close: those candidates are left out
CARD_SECONDS = {"day": 180, "swing": 1800}  # how long a plan card stays good for a Took it / Pass
STALE = 0.003  # 0.3%: a card whose price has moved more than this is marked stale
KEY_LEVELS = ("swing_high", "swing_low", "prior_high", "prior_low", "line")
LIMITS = {"day": (20, 390, "minutes"), "swing": (1, 5, "trading days")}  # day was 5-390: 5-minute plans closed on noise
# the bigger charts that must not all point against a plan (code enforces it; the AI used to be asked to prefer it)
GATE = {"day": ("1h", "4h", "1D"), "swing": ("1D", "1W")}

SYSTEM = """You help one trader plan a trade on a stock or ETF they trade by hand. Code has worked out facts and \
price levels from closed candles on several timeframes, and listed candidate plans (entry, stop, target) that already \
pass its price rules. Pick the best candidate, or answer no trade.

Rules:
- Use only the IDs given: a candidate ID (like U1 or D2) for "candidate", fact, level and conflict IDs for "support", \
"against" and "no_trade_reasons". Never invent an ID or a price.
- support: at least two fact IDs that lean the candidate's way ([+] for up, [-] for down).
- against: every major conflict listed for that direction, and every level the candidate says is in the way, plus any \
other fact against it.
- time_limit: {limit_text}.
- Prefer a candidate whose direction most bigger timeframes agree with and that has fewer levels in the way. If the \
facts are mostly against every candidate, or there are none, answer decision "no_trade" with the fact or conflict IDs \
that show why in "no_trade_reasons", candidate "", time_limit 0, empty support and against.
Answer with the JSON object only."""

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["decision", "candidate", "time_limit", "support", "against", "no_trade_reasons"],
    "properties": {
        "decision": {"type": "string", "enum": ["plan", "no_trade"]},
        "candidate": {"type": "string"},
        "time_limit": {"type": "integer"},
        "support": {"type": "array", "items": {"type": "string"}},
        "against": {"type": "array", "items": {"type": "string"}},
        "no_trade_reasons": {"type": "array", "items": {"type": "string"}},
    },
}
PER_SIDE = 5  # candidate plans listed for each direction


def system_prompt(mode: str) -> str:
    lo, hi, unit = LIMITS[mode]
    limit = (f"minutes from now, {lo} to {hi}; it ends at 16:00 ET at the latest" if mode == "day"
             else f"trading days, {lo} to {hi}, ending at that day's close")
    return SYSTEM.replace("{limit_text}", limit)


def _lean(x: int) -> str:
    return "+" if x > 0 else "-" if x < 0 else "0"


REACH = {"day": ("1D", 1.0), "swing": ("1W", 1.5)}  # the prompt lists levels within this many ATRs of price


def _reach(snap: dict) -> float | None:
    """How far from price the prompt's levels go: one daily ATR for a day trade, 1.5 weekly ATRs for a swing (keeps the
    prompt short enough for a free tier's tokens-per-minute)."""
    tf, k = REACH[snap["mode"]]
    a = next((f["atr"] for f in snap["frames"] if f["tf"] == tf and f.get("atr")), None)
    return k * a if a else None


def needs(snap: dict, distance: float) -> int | None:
    """The shortest time limit that gives a move of `distance` a fair chance: price typically travels about
    ATR x sqrt(candles), so at twice that pace it takes (distance / (2 ATR))^2 trade-chart candles. In minutes of 5-minute
    candles for a day trade, in trading days of two 4-hour candles for a swing; never under the mode's minimum."""
    atr = snap.get("trade_atr")
    if not atr:
        return None
    lo = LIMITS[snap["mode"]][0]
    bars = (distance / (2 * atr)) ** 2
    return max(lo, math.ceil(bars * 5) if snap["mode"] == "day" else math.ceil(bars / 2))


def _between(snap: dict, a: float, b: float, skip: str) -> list[dict]:
    """Bigger-timeframe swing points, prior highs and lows and lines strictly between two prices (one ID per price)."""
    lo, hi = sorted((a, b))
    context = set(snap["context_frames"])
    seen, out = set(), []
    for lv in snap["levels"]:
        if lv["tf"] in context and lv["kind"] in KEY_LEVELS and lo < lv["price"] < hi and lv["id"] != skip:
            if round(lv["price"], 2) not in seen:
                seen.add(round(lv["price"], 2))
                out.append(lv)
    return out


def gate(snap: dict, direction: str) -> str | None:
    """Why a direction is blocked, or None: when every chart of GATE that has a verdict points the other way (all
    bearish for an up trade, all bullish for a down one). Code's rule, not a request to the AI: in the 12-13 backtest
    the AI picked calls against the bigger charts 4 times in 14 plans."""
    want = "bearish" if direction == "up" else "bullish"
    frames = {f["tf"]: f["verdict"] for f in snap["frames"]}
    seen = [tf for tf in GATE[snap["mode"]] if frames.get(tf) not in (None, "no data")]
    if seen and all(frames[tf] == want for tf in seen):
        return (f"every bigger chart checked ({', '.join(seen)}) is {want}: no {'up (call)' if direction == 'up' else 'down (put)'} "
                f"plans")
    return None


def candidates(snap: dict, direction: str) -> list[dict]:
    """Plans that pass the price rules, built by code from the levels within reach: entry now, on a close through the
    nearest level ahead (within ENTRY_ATR), or on a hold of the nearest level behind; the two nearest stops at least
    STOP_ATR away; the two nearest targets giving reward:risk of MIN_RR to MAX_RR; none in a direction the gate blocks. Up to PER_SIDE per direction, IDs U1..
    and D1.., the same every time for the same snapshot."""
    price, atr = snap["price"], snap.get("trade_atr")
    if not atr:
        return []
    reach = _reach(snap)
    pool, seen = [], set()
    for lv in snap["levels"]:  # one level per price (the first listed, bigger timeframes come first)
        key = round(lv["price"], 2)
        if key in seen or lv["kind"] == "ema20" or (reach is not None and abs(lv["price"] - price) > reach):
            continue
        seen.add(key)
        pool.append(lv)
    out: list[dict] = []
    for d in ([direction] if direction in ("up", "down") else ["up", "down"]):
        if gate(snap, d):  # every bigger chart of the gate points the other way: no candidates this way
            continue
        sign = 1 if d == "up" else -1
        ahead = sorted((lv for lv in pool if sign * (lv["price"] - price) > 0), key=lambda lv: abs(lv["price"] - price))
        behind = sorted((lv for lv in pool if sign * (lv["price"] - price) < 0), key=lambda lv: abs(lv["price"] - price))
        entries = [({"id": "NOW", "price": price, "text": f"price now {price:.2f}", "tf": "", "kind": "now"}, "now")]
        if ahead and abs(ahead[0]["price"] - price) <= ENTRY_ATR * atr:
            entries.append((ahead[0], "break"))
        if behind and abs(behind[0]["price"] - price) <= ENTRY_ATR * atr:
            entries.append((behind[0], "hold"))
        side: list[dict] = []
        for entry, trigger in entries:
            e = entry["price"]
            stops = [lv for lv in pool if sign * (e - lv["price"]) >= STOP_ATR * atr]
            stops.sort(key=lambda lv: abs(e - lv["price"]))
            for stop in stops[:2]:
                risk = abs(e - stop["price"])
                targets = [lv for lv in pool if MIN_RR * risk <= sign * (lv["price"] - e) <= MAX_RR * risk]
                targets.sort(key=lambda lv: abs(lv["price"] - e))
                for target in [t for t in targets if (needs(snap, abs(t["price"] - e)) or 0) <= LIMITS[snap["mode"]][1]][:2]:
                    side.append({"direction": d, "entry": entry, "trigger": trigger, "stop": stop, "target": target,
                                 "rr": round(abs(target["price"] - e) / risk, 2), "needs": needs(snap, abs(target["price"] - e)),
                                 "between": _between(snap, e, target["price"], target["id"])})
        for n, c in enumerate(side[:PER_SIDE], 1):
            c["id"] = f"{'U' if d == 'up' else 'D'}{n}"
            out.append(c)
    return out


def render(snap: dict, direction: str, errors: list[str] | None = None) -> str:
    """What the AI is shown: the code's facts and levels with their IDs, and the conflicts for each direction."""
    asked = {"up": "up (a call or long)", "down": "down (a put or short)"}.get(direction, "either direction")
    lo, hi, unit = LIMITS[snap["mode"]]
    lines = [f"Symbol {snap['symbol']}. Mode: {snap['mode_label']}. The trader asks for: {asked}.",
             f"Price now {snap['price']:.2f} (as of {datetime.fromtimestamp(snap['price_t'], ET).strftime('%b %-d %H:%M')} ET). "
             f"Market open: {'yes' if snap['open'] else 'no'}.",
             f"Trade timeframes: {', '.join(snap['trade_frames'])}; bigger timeframes checked: {', '.join(snap['context_frames'])}.",
             f"Rules: reward:risk at least {MIN_RR}; entry within {ENTRY_ATR} ATR of price and stop at least {STOP_ATR} ATR "
             f"from the entry (ATR {snap['trade_atr']:.2f} on the {snap['trade_frames'][-1]} chart); time limit {lo}-{hi} {unit}."
             if snap.get("trade_atr") else f"Rules: reward:risk at least {MIN_RR}; time limit {lo}-{hi} {unit}.",
             "", "FACTS by timeframe (ID [lean] text); + leans up, - leans down:"]
    for fr in snap["frames"]:
        lines.append(f"{fr['tf']}: {fr['verdict']} (score {fr['score']:+d}), {fr['candles']} closed candles")
        lines += [f"  {f['id']} [{_lean(f['lean'])}] {f['text']}" for f in fr["facts"]]
    reach = _reach(snap)
    shown = [lv for lv in snap["levels"] if reach is None or abs(lv["price"] - snap["price"]) <= reach]
    lines += ["", "LEVELS (ID price: what), highest first" + (f", those within {reach:.2f} of price:" if reach else ":")]
    lines += [f"  {lv['id']} {lv['price']:.2f}: {lv['text']}" for lv in shown]
    trig = {"now": "at the price now", "break": "on a close through", "hold": "on a test that holds"}
    lines += ["", "CANDIDATE PLANS (they pass the price rules; pick one or answer no_trade):"]
    for c in candidates(snap, direction):
        e = c["entry"]
        where = trig["now"] if c["trigger"] == "now" else f"{trig[c['trigger']]} {e['id']} {e['price']:.2f}"
        way = ", ".join(f"{lv['id']} {lv['price']:.2f}" for lv in c["between"]) or "none"
        lines.append(f"  {c['id']} {c['direction']}: enter {where}; stop {c['stop']['id']} {c['stop']['price']:.2f}; "
                     f"target {c['target']['id']} {c['target']['price']:.2f}; reward:risk {c['rr']:.2f}; "
                     f"time limit at least {c['needs']} {unit}; in the way: {way}")
    if not candidates(snap, direction):
        lines.append("  none: answer no_trade")
    for d in ("up", "down"):
        a = snap["alignment"][d]
        lines += ["", f"CONFLICTS for a {d} trade ({a['status']}):"]
        lines += [f"  {c['id']} ({'major' if c['major'] else 'minor'}): {c['text']}" for c in a["conflicts"]] or ["  none"]
        if a.get("room"):
            r = a["room"]
            lines.append(f"  nearest level ahead: {r['id']} {r['price']:.2f}, {r['points']:.2f} away")
    if errors:
        lines += ["", "Your previous answer failed these checks; fix them or answer no_trade:"] + [f"  - {e}" for e in errors]
    return "\n".join(lines)


def check(ans: dict, snap: dict, direction: str) -> tuple[list[str], dict]:
    """The code's checks on one answer: the problems (empty when it passes) and the card it makes."""
    errors: list[str] = []
    levels = {lv["id"]: lv for lv in snap["levels"]}
    facts = {f["id"]: f for f in snap["facts"]}
    conflict_ids = {c["id"] for d in ("up", "down") for c in snap["alignment"][d]["conflicts"]}
    known = set(levels) | set(facts) | conflict_ids
    price, atr = snap["price"], snap.get("trade_atr")

    def texts(ids: list) -> list[dict]:
        out = []
        for i in ids:
            if i in facts:
                out.append({"id": i, "text": facts[i]["text"]})
            elif i in levels:
                out.append({"id": i, "text": levels[i]["text"]})
            else:
                c = next((c for d in ("up", "down") for c in snap["alignment"][d]["conflicts"] if c["id"] == i), None)
                if c:
                    out.append({"id": i, "text": c["text"]})
        return out

    if not isinstance(ans, dict) or ans.get("decision") not in ("plan", "no_trade"):
        return ["the answer has no decision (plan or no_trade)"], {}
    if ans["decision"] == "no_trade":
        ids = [i for i in ans.get("no_trade_reasons") or [] if i]
        bad = [i for i in ids if i not in known]
        if bad:
            errors.append(f"unknown IDs in no_trade_reasons: {', '.join(bad)}")
        if not ids:
            errors.append("no_trade needs at least one fact or conflict ID in no_trade_reasons")
        return errors, {"status": "no_trade", "reasons": texts(ids), "price": price}
    if "candidate" in ans:  # the AI picked one of the code's candidates: check it like a plan written out in full
        c = next((c for c in candidates(snap, direction) if c["id"] == ans["candidate"]), None)
        if c is None:
            return [f"candidate {ans['candidate']!r} is not one of the candidate plans"], {}
        ans = {**ans, "direction": c["direction"], "entry_level": c["entry"]["id"], "entry_trigger": c["trigger"],
               "stop_level": c["stop"]["id"], "target_level": c["target"]["id"]}
    d = ans.get("direction")
    if d not in ("up", "down"):
        return ["direction must be up or down"], {}
    if direction in ("up", "down") and d != direction:
        errors.append(f"the trader asked for {direction}, the plan is {d}")
    sign = 1 if d == "up" else -1

    def level(i: str, what: str) -> dict | None:
        if what == "entry" and i == "NOW":
            return {"id": "NOW", "price": price, "text": f"price now {price:.2f}", "tf": "", "kind": "now"}
        if i not in levels:
            errors.append(f"{what} level {i!r} is not one of the level IDs")
            return None
        return levels[i]

    entry, stop, target = level(ans.get("entry_level", ""), "entry"), level(ans.get("stop_level", ""), "stop"), \
        level(ans.get("target_level", ""), "target")
    trigger = ans.get("entry_trigger")
    if trigger not in ("now", "break", "hold"):
        errors.append("entry_trigger must be now, break or hold")
    rr = None
    if entry and stop and target:
        e, s, t = entry["price"], stop["price"], target["price"]
        if sign * (e - s) <= 0:
            errors.append(f"the stop {s:.2f} must be {'below' if sign > 0 else 'above'} the entry {e:.2f} for a {d} trade")
        if sign * (t - e) <= 0:
            errors.append(f"the target {t:.2f} must be {'above' if sign > 0 else 'below'} the entry {e:.2f} for a {d} trade")
        if atr and abs(e - price) > ENTRY_ATR * atr:
            errors.append(f"the entry {e:.2f} is {abs(e - price):.2f} from price {price:.2f}, more than {ENTRY_ATR} ATR ({atr:.2f})")
        risk, reward = abs(e - s), abs(t - e)
        if atr and risk < STOP_ATR * atr:
            errors.append(f"the stop is {risk:.2f} from the entry, under {STOP_ATR} ATR ({STOP_ATR * atr:.2f}): too tight")
        if risk > 0:
            rr = reward / risk
            if rr < MIN_RR:
                errors.append(f"reward:risk is {rr:.2f} ({reward:.2f} / {risk:.2f}), under {MIN_RR}")
            elif rr > MAX_RR:
                errors.append(f"reward:risk is {rr:.2f}, over {MAX_RR}: the stop is too close to be more than noise")
    blocked = gate(snap, d)
    if blocked:
        errors.append(blocked)
    lo, hi, unit = LIMITS[snap["mode"]]
    tl = ans.get("time_limit")
    if not isinstance(tl, int) or not lo <= tl <= hi:
        errors.append(f"time_limit must be {lo} to {hi} {unit}")
    elif entry and target:
        least = needs(snap, abs(target["price"] - entry["price"]))
        if least and tl < least:
            errors.append(f"time_limit {tl} {unit} is too short for a move of {abs(target['price'] - entry['price']):.2f}: "
                          f"it needs at least {least} {unit}" + (f", more than the {hi} allowed" if least > hi else ""))
    support = [i for i in ans.get("support") or [] if i]
    if len(support) < 2:
        errors.append("support needs at least two fact IDs")
    for i in support:
        if i not in facts:
            errors.append(f"support ID {i!r} is not a fact ID")
        elif facts[i]["lean"] != sign:
            errors.append(f"{i} doesn't lean {d}: \"{facts[i]['text']}\"")
    cited = [i for i in ans.get("against") or [] if i]
    bad = [i for i in cited if i not in known]
    if bad:
        errors.append(f"unknown IDs in against: {', '.join(bad)}")
    majors = [c for c in snap["alignment"][d]["conflicts"] if c["major"]]
    missing = [c["id"] for c in majors if c["id"] not in cited]
    if missing:
        errors.append(f"major conflicts not listed in against: {', '.join(missing)}")
    if entry and target:
        lo_p, hi_p = sorted((entry["price"], target["price"]))
        context = set(snap["context_frames"])
        between = [lv for lv in snap["levels"] if lv["tf"] in context and lv["kind"] in KEY_LEVELS
                   and lo_p < lv["price"] < hi_p and lv["id"] not in cited and lv["id"] != target["id"]]
        if between:
            errors.append("bigger-timeframe levels between entry and target are not listed in against: "
                          + ", ".join(f"{lv['id']} {lv['price']:.2f}" for lv in between))
    card = {"status": "plan", "direction": d, "price": price, "candidate": ans.get("candidate"),
            "entry": entry and {**entry, "trigger": trigger}, "stop": stop, "target": target,
            "rr": round(rr, 2) if rr else None, "time_limit": tl, "time_unit": unit,
            "support": texts(support), "against": texts(cited),
            "conflicts": snap["alignment"][d]["conflicts"]}
    return errors, card


class PlanState(TypedDict, total=False):
    snapshot: dict
    direction: str  # up | down | either
    attempts: int
    answer: dict
    errors: list[str]
    history: Annotated[list, operator.add]
    card: dict
    ai: dict
    ai_error: str
    no_candidates: bool
    decision: dict


def make_graph(ask: Callable, price_now: Callable[[str], float], now: Callable[[], datetime], checkpointer: Any = None,
               max_attempts: int = MAX_ATTEMPTS, sleep: Callable[[float], None] = time_.sleep):
    """The compiled graph. `ask(system, schema, text)` returns an agents.ask.Answer; `price_now(symbol)` the latest
    price, read again when you answer a card; `now()` the time (ET)."""

    def planner(s: PlanState) -> dict:
        snap = s["snapshot"]
        n = s.get("attempts", 0) + 1
        if not candidates(snap, s["direction"]):  # nothing passes the price rules: no need to ask
            return {"attempts": n - 1, "no_candidates": True}
        text = render(snap, s["direction"], s.get("errors"))
        for tries in (1, 2):
            try:
                a = ask(system_prompt(snap["mode"]), SCHEMA, text)
                break
            except CoachError as e:
                if tries == 1 and 0 < e.wait <= 65 and not e.spent:  # a free tier's per-minute limit: wait it out once
                    sleep(e.wait)
                    continue
                return {"attempts": n, "ai_error": str(e)}
        ai = s.get("ai") or {"tokens": 0, "usd": 0.0}
        return {"attempts": n, "answer": a.data, "ai": {"model": a.model, "provider": a.provider,
                                                         "tokens": ai["tokens"] + a.tokens, "usd": ai["usd"] + a.usd}}

    def verify(s: PlanState) -> dict:
        errors, card = check(s.get("answer") or {}, s["snapshot"], s["direction"])
        return {"errors": errors, "card": card, "history": [{"answer": s.get("answer"), "errors": errors}]}

    def finish(s: PlanState) -> dict:
        snap = s["snapshot"]
        at = now()
        base = {"symbol": snap["symbol"], "mode": snap["mode"], "attempts": s.get("attempts", 0), "made": at.timestamp(),
                "ai": s.get("ai"), "open": snap["open"], "price_t": snap["price_t"]}
        if s.get("no_candidates"):
            return {"card": {**base, "status": "no_trade", "price": snap["price"], "reasons": [
                {"id": "rules", "text": f"no entry, stop and target among the levels within reach passes the rules "
                                        f"(stop at least {STOP_ATR} ATR away, reward:risk {MIN_RR} or more)"}]}}
        if s.get("ai_error"):
            return {"card": {**base, "status": "ai_unavailable", "error": s["ai_error"], "price": snap["price"],
                             "errors": s.get("errors") or []}}
        if s.get("errors"):
            return {"card": {**base, "status": "failed", "errors": s["errors"], "price": snap["price"]}}
        card = {**s["card"], **base}
        if card["status"] == "plan":
            card["expires"] = at.timestamp() + CARD_SECONDS[snap["mode"]]
            card["until"] = time_limit_end(snap["mode"], card["time_limit"], at).timestamp()
        return {"card": card}

    def decide(s: PlanState) -> dict:
        got = interrupt({"card": s["card"]})  # paused here until you tap Took it or Pass (the node starts over then)
        card = s["card"]
        at = now()
        try:
            p = price_now(card["symbol"])
        except Exception:
            p = None
        drift = abs(p - card["price"]) / card["price"] if p else None
        choice = got.get("choice") if isinstance(got, dict) else str(got)
        return {"decision": {"choice": choice if choice in ("took", "pass") else "pass", "at": at.timestamp(),
                             "price": p, "drift_pct": round(drift * 100, 3) if drift is not None else None,
                             "expired": at.timestamp() > card["expires"],
                             "stale": drift is not None and drift > STALE}}

    g = StateGraph(PlanState)
    g.add_node("planner", planner)
    g.add_node("verify", verify)
    g.add_node("finish", finish)
    g.add_node("decide", decide)
    g.add_edge(START, "planner")
    g.add_conditional_edges("planner", lambda s: "finish" if s.get("ai_error") or s.get("no_candidates") else "verify",
                            ["finish", "verify"])
    g.add_conditional_edges("verify", lambda s: "planner" if s["errors"] and s["attempts"] < max_attempts else "finish",
                            ["planner", "finish"])
    g.add_conditional_edges("finish", lambda s: "decide" if s["card"].get("status") == "plan" else END, ["decide", END])
    g.add_edge("decide", END)
    return g.compile(checkpointer=checkpointer)
