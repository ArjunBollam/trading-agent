"""The AI desk's background watch: while you hold positions, every WATCH_MINUTES of regular hours it re-checks each one
against the bigger charts (desk.build / htf.against, code only) and follows the plans you took (Took it on the tab),
and pushes a phone alert, labelled "AI desk", only when something changes:
  - the bigger charts' status for the position changes (clear / caution / against), or a new major conflict appears;
  - a plan's stop is closed through, its target reached, or its time limit runs out (each once).
When the guard fires EXIT or Against you on a position, or its status turns "against", it also asks the AI for a short
check (agents/watch_graph.py: the AI picks intact / at risk / broken and cites code's facts; code checks it), at most
once per AI_COOLDOWN per position and AI_DAILY times a day, so it doesn't use up the free allowance the AI read needs.

It runs in its own thread of the web service and leaves the guard, the AI read and the other tabs as they are. Positions
come from the guard (logs/guard.json), only while it has updated in the last GUARD_FRESH seconds. Information only.
"""

from __future__ import annotations

import json
import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable

from . import desk

WATCH_MINUTES = 5
GUARD_FRESH = 600  # seconds: older guard positions may have been sold or expired
AI_COOLDOWN = 600
AI_DAILY = 15  # AI checks a day (about 2,500 tokens each)
EVENT_KINDS = ("exit", "against")
RANK = {"clear": 0, "caution": 1, "against": 2}
lock = threading.Lock()
SHORT = 110  # characters of each quoted fact in a phone alert (the tab and logs keep the whole text)


def short(text: str) -> str:
    return text if len(text) <= SHORT else text[:SHORT - 1].rstrip() + "…"


def mode_for(p: dict) -> str:
    """Options expiring today (and calls or puts generally) are day trades; shares are swings."""
    text = str(p.get("position", "")).lower()
    return "day" if p.get("expires_today") or " call " in f"{text} " or " put " in f"{text} " else "swing"


class Watch:
    """logs/desk/watch.json (settings and what was last seen per position), watch_log.jsonl (every alert it sent)."""

    def __init__(self, log_dir: Path):
        self.desk = desk.Desk(log_dir)
        self.folder = self.desk.folder
        self.path = self.folder / "watch.json"

    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, data: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, default=str))
        tmp.replace(self.path)

    def settings(self) -> dict:
        s = self.load().get("settings") or {}
        return {"enabled": s.get("enabled", True), "ai": s.get("ai", True)}

    def set(self, **kw) -> dict:
        with lock:
            data = self.load()
            data["settings"] = {**self.settings(), **{k: bool(v) for k, v in kw.items() if k in ("enabled", "ai")}}
            self.save(data)
        return data["settings"]

    def log(self, n: int = 30) -> list[dict]:
        return self.desk._read("watch_log.jsonl", n)

    def _alert(self, row: dict, send: Callable[[str, str, str], None] | None) -> None:
        self.desk._append("watch_log.jsonl", row)
        if send:
            send(row["title"], row["text"], row.get("priority", "default"))

    def step(self, market, positions: list[dict], events: list[dict], now: datetime, scan_cfg=None,
             drawings: Callable[[str], list] | None = None, send: Callable[[str, str, str], None] | None = None,
             ai_check: Callable[..., dict | None] | None = None) -> list[dict]:
        """One pass over your positions; the alerts it sent."""
        with lock:
            data = self.load()
            seen: dict = data.setdefault("positions", {})
            ai = data.setdefault("ai", {"day": None, "count": 0, "last": {}, "events": []})
            if ai.get("day") != now.date().isoformat():
                ai.update({"day": now.date().isoformat(), "count": 0})
            settings = self.settings()
            sent: list[dict] = []
            snaps: dict = {}
            plans = self.desk.plans()
            for p in positions:
                key, sym, d = p["position"], p["symbol"], p["direction"]
                mode = mode_for(p)
                try:
                    snap = snaps.get((sym, mode)) or desk.build(market, sym, mode, now, scan_cfg,
                                                                drawings(sym) if drawings else None)
                except Exception as e:
                    seen.setdefault(key, {})["error"] = str(e)
                    continue
                snaps[(sym, mode)] = snap
                a = snap["alignment"][d]
                majors = {c["id"]: c["text"] for c in a["conflicts"] if c["major"]}
                prev = seen.get(key)
                head = f"AI desk: {sym}"
                if prev is None or prev.get("status") is None:
                    text = (f"Watching {key} ({'day trade' if mode == 'day' else 'swing'}): bigger charts {a['status']} "
                            f"for {'a call/long' if d == 'up' else 'a put/short'}")
                    if majors:
                        text += ": " + "; ".join(short(t) for t in list(majors.values())[:2])
                    sent.append(self._row(now, sym, key, "start", head, text, "default"))
                elif prev["status"] != a["status"]:
                    worse = RANK[a["status"]] > RANK.get(prev["status"], 0)
                    new = [t for i, t in majors.items() if i not in (prev.get("majors") or [])]
                    text = f"{key}: bigger charts now {a['status']} (were {prev['status']})"
                    if new:
                        text += ": " + "; ".join(short(t) for t in new[:2])
                    sent.append(self._row(now, sym, key, "status", head, text,
                                          "high" if a["status"] == "against" and worse else "default"))
                else:
                    new = [t for i, t in majors.items() if i not in (prev.get("majors") or [])]
                    if new:
                        sent.append(self._row(now, sym, key, "conflict", head, f"{key}: new conflict: " + "; ".join(short(t) for t in new[:2]), "default"))
                seen[key] = {"status": a["status"], "majors": list(majors), "mode": mode, "symbol": sym, "direction": d,
                             "checked": now.timestamp(), "price": snap["price"], "conflicts": a["conflicts"], "room": a.get("room")}
                # the plans you took on this symbol and direction
                mine = [pl for pl in plans if pl.get("symbol") == sym and pl.get("direction") == d and not pl.get("done")]
                for pl in mine:
                    sent += self._follow(pl, market, now)
                # the AI's check, on a guard EXIT / Against you, or the status turning against
                trigger = None
                fresh = [e for e in events if e.get("symbol") == sym and e.get("kind") in EVENT_KINDS
                         and now.timestamp() - e.get("t", 0) <= 300
                         and f"{e.get('kind')}|{e.get('t')}|{key}" not in ai.get("events", [])]
                if fresh:
                    trigger = f"guard {fresh[0]['kind'].upper()}: {fresh[0].get('text', '')}"
                    ai["events"] = (ai.get("events", []) + [f"{e.get('kind')}|{e.get('t')}|{key}" for e in fresh])[-200:]
                elif prev and prev.get("status") != "against" and a["status"] == "against":
                    trigger = "bigger charts turned against: " + "; ".join(list(majors.values())[:2])
                if (trigger and ai_check and settings["ai"] and ai["count"] < AI_DAILY
                        and now.timestamp() - (ai.get("last") or {}).get(key, 0) >= AI_COOLDOWN):
                    ai["count"] += 1
                    ai.setdefault("last", {})[key] = now.timestamp()
                    try:
                        got = ai_check(snap, p, mine[-1] if mine else None, trigger)
                    except Exception as e:  # the AI being down must not stop the watch
                        got = {"error": str(e)}
                    if got and got.get("text"):
                        sent.append(self._row(now, sym, key, "ai", f"AI desk check: {sym}", got["text"],
                                              "high" if got.get("verdict") == "broken" else "default"))
                    elif got and got.get("error"):
                        seen[key]["ai_error"] = got["error"]
            self.desk.save_plans(plans)
            held = {p["position"] for p in positions}
            data["positions"] = {k: v for k, v in seen.items() if k in held}
            data["checked"] = now.timestamp()
            self.save(data)
        for row in sent:
            self._alert(row, send)
        return sent

    @staticmethod
    def _row(now: datetime, sym: str, key: str, kind: str, title: str, text: str, priority: str) -> dict:
        return {"at": now.timestamp(), "symbol": sym, "position": key, "kind": kind, "title": title, "text": text,
                "priority": priority}

    def _follow(self, pl: dict, market, now: datetime) -> list[dict]:
        """A plan's stop, target and time limit on settled 1-minute closes since you took it; each said once, then the
        plan is done."""
        sym, sign = pl["symbol"], 1 if pl["direction"] == "up" else -1
        out = []
        try:
            bars, _ = market.minutes(sym, 1)
        except Exception:
            return out
        since = [b for b in bars if b.t.timestamp() >= (pl.get("took") or 0) and b.t + timedelta(minutes=1) <= now]
        key = f"plan {pl['direction']} {sym}"
        stop = next((b for b in since if pl.get("stop") and sign * (b.c - pl["stop"]) < 0), None)
        hit = next((b for b in since if pl.get("target") and sign * ((b.h if sign > 0 else b.l) - pl["target"]) >= 0), None)
        first = min((x for x in (stop, hit) if x is not None), key=lambda b: b.t, default=None)
        if first is not None and first is stop:
            out.append(self._row(now, sym, key, "plan_stop", f"AI desk plan: {sym}",
                                 f"Your {key} plan's stop {pl['stop']:.2f} was closed through: 1m close {stop.c:.2f} at "
                                 f"{stop.t:%H:%M} ET", "high"))
            pl["done"] = "stop"
        elif first is not None:
            out.append(self._row(now, sym, key, "plan_target", f"AI desk plan: {sym}",
                                 f"Your {key} plan reached its target {pl['target']:.2f} at {hit.t:%H:%M} ET", "default"))
            pl["done"] = "target"
        elif pl.get("until") and now.timestamp() >= pl["until"]:
            last = since[-1].c if since else None
            out.append(self._row(now, sym, key, "plan_time", f"AI desk plan: {sym}",
                                 f"Your {key} plan's time limit ended at {datetime.fromtimestamp(pl['until'], now.tzinfo):%H:%M} ET"
                                 + (f"; price {last:.2f}" if last else ""), "default"))
            pl["done"] = "time"
        if pl.get("done"):
            pl["done_at"] = now.timestamp()
        return out


def regular_session(now: datetime) -> bool:
    return now.weekday() < 5 and time(9, 30) <= now.time() < time(16, 0)


def fresh_positions(log_dir: Path, now: datetime) -> tuple[list[dict], list[dict]]:
    """The guard's positions and events, if it updated in the last GUARD_FRESH seconds; otherwise none."""
    try:
        g = json.loads((Path(log_dir) / "guard.json").read_text())
    except (OSError, ValueError):
        return [], []
    try:
        updated = datetime.fromisoformat(g.get("updated") or "")
    except ValueError:
        return [], []
    if (now - updated).total_seconds() > GUARD_FRESH:
        return [], []
    return desk.positions(log_dir), g.get("events") or []


def slot(now: datetime) -> tuple[date, int]:
    return now.date(), (now.hour * 60 + now.minute) // WATCH_MINUTES
