"""The Day trader tab's backend (paperbot/daytrader.py): every option of a skill script becomes a form field, and a
command runs only as one of those options, with paths inside trader/, never trader-broker, never with API keys."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from paperbot.daytrader import NEVER, PATH_OPTIONS, SKILLS, DayTrader, Refused

FAKE = '''
import argparse, json, os, sys, time

def main(argv=None):
    ap = argparse.ArgumentParser(description="A fake skill for the tests.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("check", help="the setup's status")
    p.add_argument("symbol")
    p.add_argument("--setup", choices=["orb", "level"], default="orb")
    p.add_argument("--or-minutes", type=int, default=15)
    p.add_argument("--level", type=float)
    p.add_argument("--write", nargs="?", const="trader/entry.json", metavar="PATH")
    p.add_argument("--member", action="append")
    p.add_argument("--tickers", nargs="*")
    p.add_argument("--json", action="store_true")
    s = sub.add_parser("sleep", help="wait a long time")
    s.add_argument("--seconds", type=float, default=30)
    e = sub.add_parser("env", help="print the environment")
    a = ap.parse_args(argv)
    if a.cmd == "check":
        print(json.dumps(vars(a)))
        if a.write:
            os.makedirs("trader", exist_ok=True)
            open(a.write, "w").write("{}")
        return 1
    if a.cmd == "sleep":
        print("sleeping", flush=True)
        time.sleep(a.seconds)
        return 0
    if a.cmd == "env":
        print(json.dumps(sorted(os.environ)))
        return 0

if __name__ == "__main__":
    sys.exit(main())
'''


@pytest.fixture
def dt(tmp_path):
    folder = tmp_path / ".claude" / "skills" / "trader-entry"
    folder.mkdir(parents=True)
    (folder / "entry.py").write_text(FAKE)
    (folder / "SKILL.md").write_text("---\nname: trader-entry\ndescription: >-\n  Entry Timer. Watches a setup\n  bar by bar.\n---\n# x\n")
    budget = tmp_path / ".claude" / "skills" / "trader-budget"
    budget.mkdir(parents=True)
    (budget / "config.example.json").write_text(json.dumps({"budget": 5000, "max_loss_per_trade_usd": 50, "require_stop": True,
                                                            "flat_by": "15:55", "blocked": [], "paper": True, "broker": "alpaca"}))
    return DayTrader(tmp_path)


def wait(dt, run_id, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        r = dt.run_output(run_id)
        if not r["running"]:
            return r
        time.sleep(0.05)
    raise AssertionError("still running")


def test_every_option_of_a_script_is_read_from_the_script(dt):
    entry = next(s for s in dt.skills() if s["key"] == "entry")
    assert entry["installed"] and entry["about"] == "Entry Timer. Watches a setup bar by bar."
    cmds = {c["name"]: c for c in entry["commands"]}
    assert set(cmds) == {"check", "sleep", "env"} and cmds["check"]["about"] == "the setup's status"
    opts = {o["dest"]: o for o in cmds["check"]["options"]}
    assert set(opts) == {"symbol", "setup", "or_minutes", "level", "write", "member", "tickers", "json"}
    assert opts["symbol"]["flag"] is None and opts["symbol"]["required"]
    assert opts["setup"]["kind"] == "choice" and opts["setup"]["choices"] == ["orb", "level"]
    assert opts["or_minutes"]["kind"] == "int" and opts["or_minutes"]["default"] == 15
    assert opts["write"]["nargs"] == "?" and opts["write"]["const"] == "trader/entry.json"
    assert opts["json"]["kind"] == "flag" and opts["member"]["kind"] == "list" and opts["tickers"]["kind"] == "list"
    others = [s for s in dt.skills() if s["key"] != "entry"]
    assert all(not s["installed"] for s in others)


def test_the_form_becomes_one_command_line(dt):
    argv = dt.argv("entry", "check", {"symbol": "spy", "setup": "level", "level": 736.3, "or_minutes": 5, "write": True,
                                      "member": ["Pelosi", "Kim"], "tickers": "NVDA, AMD", "json": True})
    assert argv == ["check", "--setup", "level", "--or-minutes", "5", "--level", "736.3", "--write",
                    "--member", "Pelosi", "--member", "Kim", "--tickers", "NVDA", "AMD", "--json", "--", "spy"]
    assert dt.argv("entry", "check", {"symbol": "SPY", "write": "trader/mine.json", "json": False}) == \
        ["check", "--write", "trader/mine.json", "--", "SPY"]
    assert dt.shown("entry", ["check", "--", "SPY"]) == "python3 .claude/skills/trader-entry/entry.py check -- SPY"


@pytest.mark.parametrize("values, why", [
    ({}, "symbol is needed"),
    ({"symbol": "SPY", "bogus": 1}, "no such option"),
    ({"symbol": "--help"}, "can't start with '-'"),
    ({"symbol": "SPY", "setup": "rocket"}, "one of orb, level"),
    ({"symbol": "SPY", "or_minutes": 2.5}, "whole number"),
    ({"symbol": "SPY", "level": "abc"}, "a number"),
    ({"symbol": "SPY", "write": "/etc/passwd"}, "inside trader/"),
    ({"symbol": "SPY", "write": "../config.yaml"}, "inside trader/"),
    ({"symbol": "SPY", "write": "logs/x.json"}, "inside trader/"),
    ({"symbol": "SPY", "json": "yes"}, "on or off"),
    ({"symbol": "SP\nY"}, "one line"),
])
def test_a_bad_form_is_refused(dt, values, why):
    with pytest.raises(Refused, match=why):
        dt.argv("entry", "check", values)


def test_only_the_listed_skills_and_commands_run_and_never_the_broker(dt, tmp_path):
    broker = tmp_path / ".claude" / "skills" / "trader-broker"
    broker.mkdir(parents=True)
    (broker / "ticket.py").write_text(FAKE)
    assert "trader-broker" in NEVER and all(folder not in NEVER for _, folder, *_ in SKILLS)
    for key in ("broker", "trader-broker", "../entry"):
        with pytest.raises(Refused, match="no such skill"):
            dt.argv(key, None, {})
    with pytest.raises(Refused, match="no command"):
        dt.argv("entry", "flatten", {})
    assert "broker" not in {s["key"] for s in dt.skills()}


def test_a_run_shows_its_output_and_writes_inside_trader(dt, tmp_path):
    r = dt.start("entry", "check", {"symbol": "SPY", "write": True, "member": ["Pelosi"]})
    assert r["running"] and r["shown"].startswith("python3 .claude/skills/trader-entry/entry.py check --write")
    done = wait(dt, r["id"])
    got = json.loads(done["output"])
    assert done["code"] == 1 and got["symbol"] == "SPY" and got["member"] == ["Pelosi"] and got["write"] == "trader/entry.json"
    assert (tmp_path / "trader" / "entry.json").exists()
    assert dt.run_output(r["id"], since=done["size"])["output"] == ""
    assert [f["path"] for f in dt.files()] == ["trader/entry.json"]
    assert dt.read_file("trader/entry.json") == {"path": "trader/entry.json", "json": {}}
    with pytest.raises(Refused):
        dt.read_file("config.yaml")
    assert dt.runs()[0]["id"] == r["id"]


def test_the_scripts_get_no_api_keys(dt, monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY", "secret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setenv("SEC_USER_AGENT", "Me me@example.com")
    names = json.loads(wait(dt, dt.start("entry", "env", {})["id"])["output"])
    assert "ALPACA_API_KEY" not in names and "ANTHROPIC_API_KEY" not in names and "SEC_USER_AGENT" in names


def test_a_long_run_can_be_stopped(dt):
    r = dt.start("entry", "sleep", {"seconds": 60})
    end = time.time() + 10
    while "sleeping" not in dt.run_output(r["id"])["output"] and time.time() < end:
        time.sleep(0.05)
    stopped = dt.stop(r["id"])
    assert stopped["stopped"]
    done = wait(dt, r["id"])
    assert not done["running"] and done["code"] != 0 and done["seconds"] < 30


def test_the_limits_are_checked_and_paper_stays_on(dt, tmp_path):
    assert dt.config()["values"] == {} and dt.config()["example"]["budget"] == 5000
    saved = dt.save_config({"budget": 5000, "max_loss_per_trade_usd": 25, "require_stop": True, "flat_by": "15:55",
                            "blocked": ["tsla ", ""]})
    assert saved["values"] == {"budget": 5000, "max_loss_per_trade_usd": 25, "require_stop": True, "flat_by": "15:55",
                               "blocked": ["TSLA"], "paper": True}
    assert json.loads((tmp_path / "trader" / "config.json").read_text())["paper"] is True
    for bad, why in [({"nope": 1}, "isn't a setting"), ({"budget": "lots"}, "a number"), ({"budget": -5}, "negative"),
                     ({"require_stop": 1}, "true or false"), ({"flat_by": "4pm"}, "HH:MM"), ({"blocked": "TSLA"}, "list")]:
        with pytest.raises(Refused, match=why):
            dt.save_config(bad)
    assert dt.save_config({"paper": False})["values"]["paper"] is True


def test_the_installed_skills_all_load(tmp_path):
    """The real ten, when they are installed: every command and option reaches the page, and each command's form
    with no values (or just its required ones) makes a command line."""
    root = Path(__file__).resolve().parents[1]
    if not (root / ".claude" / "skills" / "trader-entry" / "entry.py").exists():
        pytest.skip("day-trader-skill isn't installed here")
    skills = DayTrader(root).skills()
    assert [s["key"] for s in skills] == [k for k, *_ in SKILLS] and all(s["installed"] and not s.get("error") for s in skills)
    counts = {s["key"]: len(s["commands"]) for s in skills}
    assert counts == {"scanner": 3, "news": 1, "entry": 3, "exit": 2, "timemachine": 2, "budget": 1, "risk": 1,
                      "alerts": 6, "analyst": 1, "pelosi": 4}
    dt = DayTrader(root)
    for s in skills:
        for c in s["commands"]:
            needed = {o["dest"]: "trader/x.txt" if o["dest"] in PATH_OPTIONS else ["SPY"] if o["kind"] == "list" else "SPY"
                      for o in c["options"] if o["flag"] is None and o["required"]}
            assert dt.argv(s["key"], c["name"], needed)[:1] == ([c["name"]] if c["name"] else [])[:1]


def test_the_day_trader_routes(tmp_path):
    import yaml

    from paperbot.web.server import create_app

    base = yaml.safe_load((Path(__file__).resolve().parents[1] / "config.yaml").read_text())
    base["log_dir"] = str(tmp_path / "logs")
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(base))
    folder = tmp_path / ".claude" / "skills" / "trader-entry"
    folder.mkdir(parents=True)
    (folder / "entry.py").write_text(FAKE)
    web = TestClient(create_app(tmp_path / "config.yaml", token="t0k"), base_url="http://127.0.0.1")
    post = lambda url, body: web.post(url, json=body, headers={"X-Paperbot-Token": "t0k"})  # noqa: E731
    page = web.get("/")
    assert 'data-tab="daytrader"' in page.text and "daytrader.js" in page.text
    d = web.get("/api/daytrader").json()
    assert [s["key"] for s in d["skills"]][:3] == ["scanner", "news", "entry"] and d["runs"] == []
    assert web.post("/api/daytrader/run", json={"skill": "entry", "command": "check", "values": {"symbol": "SPY"}}).status_code == 403
    assert post("/api/daytrader/preview", {"skill": "entry", "command": "check", "values": {"symbol": "SPY"}}).json() == \
        {"shown": "python3 .claude/skills/trader-entry/entry.py check -- SPY"}
    bad = post("/api/daytrader/run", {"skill": "entry", "command": "check", "values": {"symbol": "SPY", "write": "/tmp/x"}})
    assert bad.status_code == 400 and "inside trader/" in bad.json()["error"]
    assert post("/api/daytrader/run", {"skill": "broker", "command": None, "values": {}}).status_code == 400
    r = post("/api/daytrader/run", {"skill": "entry", "command": "check", "values": {"symbol": "SPY"}}).json()
    end = time.time() + 20
    while web.get(f"/api/daytrader/runs/{r['id']}").json()["running"] and time.time() < end:
        time.sleep(0.05)
    out = web.get(f"/api/daytrader/runs/{r['id']}").json()
    assert out["code"] == 1 and json.loads(out["output"])["symbol"] == "SPY"
    assert web.get("/api/daytrader/runs/999").status_code == 404
    assert web.get("/api/daytrader/file?path=config.yaml").status_code == 400
    assert post("/api/daytrader/config", {"values": {"budget": "x"}}).status_code == 400
