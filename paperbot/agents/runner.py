"""Runs the trade-plan graph for the AI desk tab in the background and keeps each run's LangGraph thread, so a card
waiting for your Took it / Pass can be resumed. Threads live in memory (LangGraph's InMemorySaver): a card is good for
3 minutes (day) or 30 (swing), so one left over from before a restart is simply recorded as answered without a card."""

from __future__ import annotations

import secrets
import threading
from datetime import datetime
from typing import Callable

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from ..desk import Desk
from .plan_graph import make_graph

KEEP = 30  # runs kept in memory for the tab


class DeskRunner:
    def __init__(self, desk: Desk, make_ask: Callable, price_now: Callable[[str], float], now: Callable[[], datetime]):
        self.desk, self.make_ask, self.price_now, self.now = desk, make_ask, price_now, now
        self.saver = InMemorySaver()
        self.runs: dict[str, dict] = {}
        self.graphs: dict[str, object] = {}
        self.lock = threading.Lock()

    def start(self, snap: dict, direction: str, wait: bool = False) -> str:
        """Start a plan run on a snapshot (desk.build) in the background; its id."""
        rid = f"{snap['symbol']}-{snap['mode']}-{int(self.now().timestamp())}-{secrets.token_hex(2)}"
        run = {"id": rid, "symbol": snap["symbol"], "mode": snap["mode"], "direction": direction, "status": "running",
               "started": self.now().timestamp(), "price": snap["price"]}
        with self.lock:
            self.runs[rid] = run
            for old in list(self.runs)[:-KEEP]:
                self.runs.pop(old, None)
                self.graphs.pop(old, None)
        t = threading.Thread(target=self._run, args=(rid, snap, direction), daemon=True)
        t.start()
        if wait:
            t.join()
        return rid

    def _config(self, rid: str) -> dict:
        return {"configurable": {"thread_id": f"desk:{rid}"}}

    def _run(self, rid: str, snap: dict, direction: str) -> None:
        run = self.runs[rid]
        try:
            graph = make_graph(self.make_ask(), self.price_now, self.now, self.saver)
            self.graphs[rid] = graph
            graph.invoke({"snapshot": snap, "direction": direction, "attempts": 0}, self._config(rid))
            state = graph.get_state(self._config(rid))
            values = state.values
            run.update({"status": "waiting" if state.next else "done", "card": values.get("card"),
                        "history": values.get("history") or [], "finished": self.now().timestamp()})
        except Exception as e:  # a bug or a data problem: shown on the tab, never silent
            run.update({"status": "done", "card": {"status": "error", "error": f"{type(e).__name__}: {e}",
                                                   "symbol": snap["symbol"], "mode": snap["mode"]},
                        "finished": self.now().timestamp()})
        self.desk.record_run({k: run.get(k) for k in ("id", "symbol", "mode", "direction", "started", "finished",
                                                      "price", "status", "card", "history")})

    def decide(self, rid: str, choice: str) -> dict:
        """Your answer to a waiting card: "took" (you entered on your own) or "pass"."""
        if choice not in ("took", "pass"):
            raise ValueError("choice must be took or pass")
        run, graph = self.runs.get(rid), self.graphs.get(rid)
        if run is None or graph is None or run.get("status") != "waiting":
            raise ValueError("that card isn't waiting for an answer (answered already, or from before a restart)")
        graph.invoke(Command(resume={"choice": choice}), self._config(rid))
        decision = graph.get_state(self._config(rid)).values.get("decision") or {}
        run.update({"status": "done", "decision": decision})
        card = run.get("card") or {}
        if decision.get("choice") == "took":  # the background watch follows it from here (desk_watch.py)
            self.desk.add_plan({"id": rid, "symbol": run["symbol"], "mode": run["mode"], "direction": card.get("direction"),
                                "entry": (card.get("entry") or {}).get("price"), "stop": (card.get("stop") or {}).get("price"),
                                "target": (card.get("target") or {}).get("price"), "until": card.get("until"),
                                "stop_text": (card.get("stop") or {}).get("text"), "target_text": (card.get("target") or {}).get("text"),
                                "took": decision.get("at"), "done": None})
        self.desk.record_decision({"id": rid, "symbol": run["symbol"], "mode": run["mode"], **decision,
                                   "direction": card.get("direction"), "plan_price": card.get("price"),
                                   "entry": (card.get("entry") or {}).get("price"), "stop": (card.get("stop") or {}).get("price"),
                                   "target": (card.get("target") or {}).get("price"), "until": card.get("until")})
        return decision

    def list(self) -> list[dict]:
        with self.lock:
            return [dict(r) for r in reversed(list(self.runs.values()))]
