"""The Day Trader page's backend: runs the day-trader-skill scripts in `.claude/skills/` for the web page.

The ten skills (Jakeschincariol/day-trader-skill, minus trader-broker, which places orders and is not installed) are
plain Python command-line tools. The page gets every command and option they have from the scripts themselves
(`daytrader_schema.py`, in its own process), and runs a command only as `python -I SCRIPT COMMAND --option value`
built here from that list: no shell, no option or command that isn't in it, and file paths only inside `trader/`.
The scripts are third-party code, so they run in their own process with a bare environment (no API keys).

Nothing here places, changes or cancels an order. trader-budget writes a proposed order to `trader/orders.json`;
it goes nowhere.
"""

from __future__ import annotations

import json
import math
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

# (key, folder, script, title, the step it is in the workflow: "trade" ones run in order for one trade)
SKILLS = [
    ("scanner", "trader-scanner", "scan.py", "Chart scanner", "trade"),
    ("news", "trader-news", "news.py", "News monitor", "trade"),
    ("entry", "trader-entry", "entry.py", "Entry timer", "trade"),
    ("exit", "trader-exit", "exit.py", "Exit planner", "trade"),
    ("timemachine", "trader-timemachine", "timemachine.py", "Time machine", "trade"),
    ("budget", "trader-budget", "size.py", "Budget manager", "trade"),
    ("risk", "trader-risk", "check.py", "Risk manager", "trade"),
    ("alerts", "trader-alerts", "alerts.py", "Price alerts", "open"),
    ("analyst", "trader-analyst", "facts.py", "Earnings analyst", "research"),
    ("pelosi", "trader-pelosi", "ptr.py", "Pelosi tracker", "research"),
]
NEVER = {"trader-broker"}  # places orders: never run from here, even if someone installs it

# Commands that keep running until something happens: they get longer to finish.
LONG = {("entry", "watch"): 8 * 3600, ("scanner", "universe"): 3600, ("scanner", "daily"): 3600, ("scanner", "orb"): 3600}
DEFAULT_TIMEOUT = 20 * 60
MAX_RUNNING = 6
MAX_OUTPUT = 2_000_000  # characters kept per run
KEEP_RUNS = 60

# Options whose value is a file the script reads or writes: only paths inside trader/ are allowed.
PATH_OPTIONS = {"out", "write", "state", "rules", "plan", "config", "portfolio", "prices", "watchlist", "universe",
                "orders", "offline", "pdf_dir", "metrics", "from_file", "text_file", "targets", "prices_out", "from"}
TEXT = re.compile(r"^[^\x00-\x1f\x7f]{1,300}$")
SAFE_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SEC_USER_AGENT")


class Refused(ValueError):
    """A request the page may not make (an unknown option, a bad value, a path outside trader/)."""


def _about(skill_md: Path) -> str:
    """The skill's own description, from its SKILL.md front matter."""
    try:
        text = skill_md.read_text(encoding="utf-8")
    except OSError:
        return ""
    head = text.split("---")[1] if text.startswith("---") else ""
    block = re.search(r"^description:[ \t]*(?:>-?|\|-?)[ \t]*\n((?:[ \t]+\S.*(?:\n|$))+)", head, re.M)
    line = re.search(r"^description:[ \t]*(\S.*)$", head, re.M)
    return " ".join((block or line).group(1).split()) if block or line else ""


@dataclass
class Run:
    id: int
    skill: str
    command: str | None
    argv: list[str]
    shown: str
    started: float
    proc: subprocess.Popen | None = None
    output: list[str] = field(default_factory=list)
    size: int = 0
    code: int | None = None
    ended: float | None = None
    stopped: bool = False

    def summary(self) -> dict:
        return {"id": self.id, "skill": self.skill, "command": self.command, "shown": self.shown,
                "started": self.started, "ended": self.ended, "code": self.code, "stopped": self.stopped,
                "running": self.code is None, "seconds": round((self.ended or time.time()) - self.started, 1)}


class DayTrader:
    def __init__(self, root: Path, python: str = sys.executable, clock=time.time):
        self.root = Path(root).resolve()
        self.skills_dir = self.root / ".claude" / "skills"
        self.data_dir = self.root / "trader"
        self.python = python
        self.clock = clock
        self._schemas: dict[str, tuple[float, dict]] = {}
        self._runs: dict[int, Run] = {}
        self._next = 1
        self._lock = threading.Lock()

    # --- what the skills offer ---

    def script(self, key: str) -> Path:
        for k, folder, script, *_ in SKILLS:
            if k == key and folder not in NEVER:
                return self.skills_dir / folder / script
        raise Refused(f"no such skill: {key}")

    def _describe(self, path: Path) -> dict:
        mtime = path.stat().st_mtime
        cached = self._schemas.get(str(path))
        if cached and cached[0] == mtime:
            return cached[1]
        out = subprocess.run([self.python, "-I", str(Path(__file__).with_name("daytrader_schema.py")), str(path)],
                             capture_output=True, text=True, timeout=60, cwd=self.root, env=self._env(), check=False)
        if out.returncode != 0:
            raise RuntimeError(f"couldn't read {path.name}'s options: {out.stderr.strip()[-300:]}")
        d = json.loads(out.stdout)
        self._schemas[str(path)] = (mtime, d)
        return d

    def skills(self) -> list[dict]:
        rows = []
        for key, folder, script, title, step in SKILLS:
            path = self.skills_dir / folder / script
            row = {"key": key, "folder": folder, "script": script, "title": title, "step": step,
                   "installed": path.exists(), "about": _about(self.skills_dir / folder / "SKILL.md"), "commands": []}
            if path.exists():
                try:
                    row["commands"] = self._describe(path)["commands"]
                except (RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
                    row["error"] = str(e)
            rows.append(row)
        return rows

    def _command(self, key: str, command: str | None) -> dict:
        for c in self._describe(self.script(key))["commands"]:
            if c["name"] == command:
                return c
        raise Refused(f"{key} has no command {command!r}")

    # --- turning the page's form into a command line ---

    def _path(self, value: str) -> str:
        p = Path(value)
        if p.is_absolute() or ".." in p.parts:
            raise Refused(f"{value}: give a path inside trader/, like trader/plan.json")
        full = (self.root / p).resolve()
        if full != self.data_dir and self.data_dir not in full.parents:
            raise Refused(f"{value}: only files inside trader/ can be read or written from the page")
        return str(p)

    def _text(self, opt: dict, value) -> str:
        s = str(value).strip()
        if not TEXT.match(s):
            raise Refused(f"{opt['flag'] or opt['dest']}: one line of text, up to 300 characters")
        if s.startswith("-") and opt["kind"] not in ("int", "float"):
            raise Refused(f"{opt['flag'] or opt['dest']}: a value can't start with '-'")
        return self._path(s) if opt["dest"] in PATH_OPTIONS else s

    def _number(self, opt: dict, value) -> str:
        try:
            x = float(value)
        except (TypeError, ValueError):
            raise Refused(f"{opt['flag'] or opt['dest']}: a number") from None
        if not math.isfinite(x):
            raise Refused(f"{opt['flag'] or opt['dest']}: a number")
        if opt["kind"] == "int":
            if x != int(x):
                raise Refused(f"{opt['flag'] or opt['dest']}: a whole number")
            return str(int(x))
        return str(int(x)) if x == int(x) and abs(x) < 1e15 else repr(x)

    def argv(self, key: str, command: str | None, values: dict) -> list[str]:
        """The command line for these form values, or Refused. Empty values mean "the script's default"."""
        spec = self._command(key, command)
        opts = {o["dest"]: o for o in spec["options"] + spec.get("shared", [])}
        unknown = set(values) - set(opts)
        if unknown:
            raise Refused(f"no such option: {', '.join(sorted(unknown))}")
        flags: list[str] = []
        positional: list[str] = []
        for dest, opt in opts.items():
            v = values.get(dest)
            empty = v is None or v is False or v == "" or v == []
            if empty:
                if opt["flag"] is None and opt["required"]:
                    raise Refused(f"{dest} is needed")
                continue
            if opt["kind"] == "flag":
                if v is not True:
                    raise Refused(f"{opt['flag']}: on or off")
                flags.append(opt["flag"])
                continue
            if opt["nargs"] == "?" and opt["flag"]:  # --write alone, or --write PATH
                flags += [opt["flag"]] if v is True else [opt["flag"], self._text(opt, v)]
                continue
            if opt["kind"] == "list":
                items = v if isinstance(v, list) else re.split(r"[\s,]+", str(v).strip())
                items = [self._text(opt, i) for i in items if str(i).strip()]
                if not items:
                    continue
                if opt["flag"] is None:
                    positional += items
                elif opt.get("nargs") is None:  # action="append": the flag once per value
                    for i in items:
                        flags += [opt["flag"], i]
                else:
                    flags += [opt["flag"], *items]
                continue
            if opt["kind"] == "choice":
                s = str(v)
                if s not in opt["choices"]:
                    raise Refused(f"{opt['flag'] or dest}: one of {', '.join(opt['choices'])}")
            elif opt["kind"] in ("int", "float"):
                s = self._number(opt, v)
            else:
                s = self._text(opt, v)
            if opt["flag"] is None:
                positional.append(s)
            else:
                flags += [opt["flag"], s]
        return ([command] if command else []) + flags + (["--", *positional] if positional else [])

    # --- running ---

    def _env(self) -> dict:
        env = {k: os.environ[k] for k in SAFE_ENV if k in os.environ}
        env.update({"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"})
        return env

    def shown(self, key: str, argv: list[str]) -> str:
        """The same command, to paste into a terminal in the project folder."""
        rel = self.script(key).relative_to(self.root)
        return "python3 " + shlex.join([str(rel), *argv])

    def start(self, key: str, command: str | None, values: dict, popen=subprocess.Popen) -> dict:
        argv = self.argv(key, command, values)
        with self._lock:
            if sum(1 for r in self._runs.values() if r.code is None) >= MAX_RUNNING:
                raise Refused(f"{MAX_RUNNING} commands are already running; stop one first")
            run = Run(self._next, key, command, argv, self.shown(key, argv), self.clock())
            self._next += 1
            self._runs[run.id] = run
            for old in sorted(self._runs)[:-KEEP_RUNS]:
                if self._runs[old].code is not None:
                    del self._runs[old]
        self.data_dir.mkdir(exist_ok=True)
        try:
            run.proc = popen([self.python, "-I", str(self.script(key)), *argv], cwd=self.root, env=self._env(),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             text=True, encoding="utf-8", errors="replace", bufsize=1, start_new_session=True)
        except OSError as e:
            run.output.append(f"couldn't start: {e}\n")
            run.code, run.ended = -1, self.clock()
            return run.summary()
        limit = LONG.get((key, command), DEFAULT_TIMEOUT)
        threading.Thread(target=self._read, args=(run,), daemon=True, name=f"daytrader-{run.id}").start()
        threading.Thread(target=self._time_limit, args=(run, limit), daemon=True).start()
        return run.summary()

    def _read(self, run: Run) -> None:
        for line in run.proc.stdout:
            with self._lock:
                if run.size < MAX_OUTPUT:
                    run.output.append(line)
                    run.size += len(line)
        code = run.proc.wait()
        with self._lock:
            run.code, run.ended = code, self.clock()

    def _time_limit(self, run: Run, seconds: float) -> None:
        try:
            run.proc.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            with self._lock:
                run.output.append(f"\n(stopped after {seconds / 60:.0f} minutes)\n")
            self._kill(run)

    def _kill(self, run: Run) -> None:
        try:
            os.killpg(run.proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            return
        try:
            run.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(run.proc.pid, signal.SIGKILL)
            except OSError:
                pass

    def stop(self, run_id: int) -> dict:
        run = self._runs.get(run_id)
        if run is None:
            raise KeyError(run_id)
        if run.code is None and run.proc is not None:
            run.stopped = True
            self._kill(run)
        return run.summary()

    def runs(self) -> list[dict]:
        with self._lock:
            return [r.summary() for r in sorted(self._runs.values(), key=lambda r: -r.id)]

    def run_output(self, run_id: int, since: int = 0) -> dict:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                raise KeyError(run_id)
            text = "".join(run.output)
            return run.summary() | {"output": text[since:], "size": len(text)}

    # --- the trader/ folder: limits and the files the skills hand each other ---

    def example_config(self) -> dict:
        try:
            return json.loads((self.skills_dir / "trader-budget" / "config.example.json").read_text())
        except (OSError, ValueError):
            return {}

    def config(self) -> dict:
        path = self.data_dir / "config.json"
        try:
            mine = json.loads(path.read_text())
        except FileNotFoundError:
            mine = {}
        except ValueError as e:
            return {"error": f"trader/config.json isn't valid JSON: {e}", "values": {}, "example": self.example_config()}
        return {"values": mine, "example": self.example_config(), "exists": path.exists()}

    def save_config(self, values: dict) -> dict:
        example = self.example_config()
        current = self.config().get("values", {})
        out = dict(current)
        for k, v in values.items():
            if k not in example:
                raise Refused(f"{k} isn't a setting")
            want = example[k]
            if isinstance(want, bool):
                if not isinstance(v, bool):
                    raise Refused(f"{k}: true or false")
            elif isinstance(want, (int, float)):
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                    raise Refused(f"{k}: a number")
                if v < 0:
                    raise Refused(f"{k}: can't be negative")
            elif isinstance(want, list):
                if not isinstance(v, list) or not all(isinstance(i, str) for i in v):
                    raise Refused(f"{k}: a list of tickers")
                v = [i.strip().upper() for i in v if i.strip()]
                if not all(re.match(r"^[A-Z][A-Z0-9.\-]{0,9}$", i) for i in v):
                    raise Refused(f"{k}: a list of tickers")
            elif isinstance(want, str):
                if not isinstance(v, str) or (v and not TEXT.match(v)):
                    raise Refused(f"{k}: one line of text")
                if k.startswith("no_entries") or k == "flat_by":
                    if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", v):
                        raise Refused(f"{k}: a New York time, HH:MM")
            out[k] = v
        out["paper"] = True  # paperbot is paper trading only
        self.data_dir.mkdir(exist_ok=True)
        tmp = self.data_dir / "config.json.tmp"
        tmp.write_text(json.dumps(out, indent=2) + "\n")
        tmp.replace(self.data_dir / "config.json")
        return self.config()

    def files(self) -> list[dict]:
        if not self.data_dir.exists():
            return []
        rows = []
        for p in sorted(self.data_dir.rglob("*")):
            if p.is_file() and p.suffix in (".json", ".txt", ".csv") and not p.name.endswith(".tmp"):
                st = p.stat()
                rows.append({"path": str(p.relative_to(self.root)), "size": st.st_size, "modified": st.st_mtime})
        return rows

    def read_file(self, rel: str) -> dict:
        path = self.root / self._path(rel)
        if not path.is_file():
            raise KeyError(rel)
        if path.stat().st_size > 1_000_000:
            raise Refused(f"{rel} is over 1 MB; open it in an editor")
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            return {"path": rel, "json": json.loads(text)}
        except ValueError:
            return {"path": rel, "text": text}
