"""The AI desk watch's check on a position, as a LangGraph graph: ask (AI) -> verify (code) -> one retry -> done.

Started by the background watch (desk_watch.py) when the guard fires EXIT or Against you, or the bigger charts turn
against a position. The AI picks one verdict, "intact", "at_risk" or "broken", and cites the IDs of code's facts; it
writes no prose. Code checks it: every ID exists; "broken" needs the plan's stop closed through or a major conflict;
"intact" needs the stop not broken (when there's a plan) and two facts leaning the position's way; "at_risk" needs a fact
or conflict against it. The phone alert is the verdict and the cited facts' own text.
"""

from __future__ import annotations

import operator
from typing import Annotated, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from ..coach import CoachError
from ..desk_watch import short
from .plan_graph import _lean, _reach

WORDS = {"intact": "plan intact", "at_risk": "at risk", "broken": "plan broken"}

SYSTEM = """You check one open position for a trader who trades by hand. Code has worked out facts about the bigger \
charts, the trader's plan if they have one, and what just happened. Pick a verdict: "intact" (the reasons for the \
position still hold), "at_risk" (something important is against it) or "broken" (the plan's stop was closed through, \
or a major conflict now stands against it). Cite the IDs of the facts that show it, two to four. Use only IDs given; \
never invent an ID or a price. Answer with the JSON object only."""

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["verdict", "cite"],
    "properties": {"verdict": {"type": "string", "enum": ["intact", "at_risk", "broken"]},
                   "cite": {"type": "array", "items": {"type": "string"}}},
}


def plan_facts(plan: dict | None, price: float) -> list[dict]:
    """The plan as facts with IDs (P.STOP, P.TARGET, P.TIME), from the plan and the price now."""
    if not plan:
        return []
    sign = 1 if plan["direction"] == "up" else -1
    out = []
    if plan.get("stop"):
        broken = plan.get("done") == "stop" or sign * (price - plan["stop"]) < 0
        out.append({"id": "P.STOP", "lean": -sign if broken else 0, "broken": broken,
                    "text": f"the plan's stop {plan['stop']:.2f} {'was closed through' if broken else 'holds'} (price {price:.2f})"})
    if plan.get("target"):
        out.append({"id": "P.TARGET", "lean": 0, "text": f"the plan's target is {plan['target']:.2f}, "
                                                          f"{abs(plan['target'] - price):.2f} from price"})
    return out


def render(snap: dict, position: dict, plan: dict | None, trigger: str) -> str:
    d = position["direction"]
    a = snap["alignment"][d]
    lines = [f"Position: {position['position']} ({'up: a call or long' if d == 'up' else 'down: a put or short'}).",
             f"{snap['symbol']} price now {snap['price']:.2f}. What just happened: {trigger}", "", "PLAN:"]
    pf = plan_facts(plan, snap["price"])
    lines += [f"  {f['id']} {f['text']}" for f in pf] or ["  none taken on the AI desk"]
    lines += ["", "FACTS (ID [lean] text); + leans up, - leans down:"]
    for fr in snap["frames"]:
        lines += [f"  {f['id']} [{_lean(f['lean'])}] {f['text']}" for f in fr["facts"]]
    lines += ["", f"CONFLICTS for this position ({a['status']}):"]
    lines += [f"  {c['id']} ({'major' if c['major'] else 'minor'}): {c['text']}" for c in a["conflicts"]] or ["  none"]
    reach = _reach(snap)
    near = [lv for lv in snap["levels"] if reach is None or abs(lv["price"] - snap["price"]) <= reach / 2]
    lines += ["", "LEVELS near price:"] + [f"  {lv['id']} {lv['price']:.2f}: {lv['text']}" for lv in near[:20]]
    return "\n".join(lines)


def check(ans: dict, snap: dict, position: dict, plan: dict | None) -> tuple[list[str], dict]:
    d = position["direction"]
    sign = 1 if d == "up" else -1
    facts = {f["id"]: f for f in snap["facts"]}
    pf = {f["id"]: f for f in plan_facts(plan, snap["price"])}
    conflicts = {c["id"]: c for c in snap["alignment"][d]["conflicts"]}
    levels = {lv["id"]: lv for lv in snap["levels"]}
    verdict, cite = ans.get("verdict"), [i for i in ans.get("cite") or [] if i]
    errors = []
    if verdict not in WORDS:
        return ["verdict must be intact, at_risk or broken"], {}
    bad = [i for i in cite if i not in facts and i not in pf and i not in conflicts and i not in levels]
    if bad:
        errors.append(f"unknown IDs: {', '.join(bad)}")
    if not cite:
        errors.append("cite at least one ID")
    stop_broken = bool(pf.get("P.STOP", {}).get("broken"))
    leans = [(facts.get(i) or pf.get(i) or {}).get("lean", 0) for i in cite]
    if verdict == "broken" and not (("P.STOP" in cite and stop_broken) or any(conflicts.get(i, {}).get("major") for i in cite)):
        errors.append("broken needs the plan's stop closed through (P.STOP) or a major conflict cited")
    if verdict == "intact":
        if stop_broken:
            errors.append("the plan's stop was closed through: it can't be intact")
        if sum(1 for x in leans if x == sign) < 2:
            errors.append(f"intact needs two cited facts leaning {d}")
    if verdict == "at_risk" and not (any(x == -sign for x in leans) or any(i in conflicts for i in cite)):
        errors.append("at_risk needs a cited fact or conflict against the position")

    def text(i: str) -> str:
        return (facts.get(i) or pf.get(i) or conflicts.get(i) or levels.get(i) or {}).get("text", i)

    card = {"verdict": verdict, "cited": [{"id": i, "text": text(i)} for i in cite if i not in bad],
            "text": f"{position['position']}: AI says {WORDS[verdict]}. " + "; ".join(short(text(i)) for i in cite[:3] if i not in bad)}
    return errors, card


class WatchState(TypedDict, total=False):
    snapshot: dict
    position: dict
    plan: dict
    trigger: str
    attempts: int
    answer: dict
    errors: list[str]
    history: Annotated[list, operator.add]
    card: dict
    ai_error: str
    tokens: int


def make_graph(ask: Callable, max_attempts: int = 2):
    def asker(s: WatchState) -> dict:
        text = render(s["snapshot"], s["position"], s.get("plan"), s["trigger"])
        if s.get("errors"):
            text += "\n\nYour previous answer failed these checks; fix them:\n" + "\n".join(f"  - {e}" for e in s["errors"])
        try:
            a = ask(SYSTEM, SCHEMA, text)
        except CoachError as e:
            return {"attempts": s.get("attempts", 0) + 1, "ai_error": str(e)}
        return {"attempts": s.get("attempts", 0) + 1, "answer": a.data, "tokens": s.get("tokens", 0) + a.tokens}

    def verify(s: WatchState) -> dict:
        errors, card = check(s.get("answer") or {}, s["snapshot"], s["position"], s.get("plan"))
        return {"errors": errors, "card": card, "history": [{"answer": s.get("answer"), "errors": errors}]}

    g = StateGraph(WatchState)
    g.add_node("ask", asker)
    g.add_node("verify", verify)
    g.add_edge(START, "ask")
    g.add_conditional_edges("ask", lambda s: END if s.get("ai_error") else "verify", ["verify", END])
    g.add_conditional_edges("verify", lambda s: "ask" if s["errors"] and s["attempts"] < max_attempts else END, ["ask", END])
    return g.compile()


def ai_check(ask: Callable) -> Callable:
    """The desk watch's ai_check(snap, position, plan, trigger): the verdict and its alert text, or the reason there's none."""
    graph = make_graph(ask)

    def run(snap: dict, position: dict, plan: dict | None, trigger: str) -> dict:
        out = graph.invoke({"snapshot": snap, "position": position, "plan": plan, "trigger": trigger, "attempts": 0})
        if out.get("ai_error"):
            return {"error": out["ai_error"]}
        if out.get("errors"):
            return {"error": "the AI's answers failed code's checks: " + "; ".join(out["errors"])}
        return {**out["card"], "tokens": out.get("tokens")}

    return run
