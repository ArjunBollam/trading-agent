"""The AI signal check (paperbot/ai_audit.py): code works out the AI's tests, a number that isn't in the evidence is a
misread, the AI contradicting its own tests is said, a day's allowance is kept, and the AI desk's routes. No network:
the AI is a scripted stand-in."""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

from paperbot import ai_audit as aa
from test_desk import TZ, FakeMarket, web  # noqa: F401 - the web fixture

from paperbot.config import Config


def _item(**kw) -> aa.Item:
    base = dict(id="SPY|5m|sr|break|short|1", symbol="SPY", tf="5m", source="sr", label="S/R break down", t=1.0,
                claim="the 11:29 candle closed below the pivot support 707.55 after the candle before closed at or above it",
                rows=[("11:28", 708.03, 708.06, 707.81, 707.88, 93116), ("11:29", 707.86, 707.89, 707.39, 707.43, 139107)],
                facts={"level": [("11:29", 707.55), ("11:28", 707.55)]})
    return aa.Item(**{**base, **kw})


def _test(a_t, a, op, b_t, b, num=0.0, k=1):
    return {"a_t": a_t, "a": a, "op": op, "k": k, "b_t": b_t, "b": b, "num": num}


def test_code_works_out_the_tests_and_its_arithmetic_wins():
    it = _item()
    # 12-14: gpt-oss-20b answered "733.00 >= 749.60"; here the AI says invalid but its own tests hold
    answer = {"checks": [{"id": it.id, "verdict": "invalid", "reason": "close below the level, previous at or above",
                          "tests": [_test("11:29", "c", "<", "11:29", "level"), _test("11:28", "c", ">=", "11:28", "level")]}]}
    (r,) = aa.check([it], answer)
    assert r["verdict"] == "valid" and r["said"] == "invalid"
    assert [t["holds"] for t in r["tests"]] == [True, True] and r["tests"][0]["a_value"] == 707.43


def test_a_number_not_in_the_evidence_is_a_misread():
    it = _item()
    answer = {"checks": [{"id": it.id, "verdict": "valid", "reason": "x", "tests": [_test("11:27", "c", "<", "11:29", "level")]}]}
    assert aa.check([it], answer)[0]["verdict"] == "AI misread"
    none = {"checks": [{"id": it.id, "verdict": "valid", "reason": "x", "tests": []}]}
    assert aa.check([it], none)[0]["verdict"] == "AI misread"  # a verdict with nothing to back it
    assert aa.check([it], {"checks": []})[0]["verdict"] == "no answer"


def test_wicks_bodies_and_multipliers():
    it = _item(id="h", source="cdl", label="Hammer", rows=[("Nov 27", 725.86, 729.15, 719.61, 728.32, 1)], facts={})
    answer = {"checks": [{"id": "h", "verdict": "valid", "reason": "hammer", "tests": [
        _test("Nov 27", "lower", ">=", "Nov 27", "body", k=2), _test("Nov 27", "upper", "<=", "Nov 27", "body")]}]}
    (r,) = aa.check([it], answer)
    assert r["verdict"] == "valid" and round(r["tests"][0]["a_value"], 2) == 6.25 and round(r["tests"][0]["b_value"], 2) == 4.92


def test_unsure_stays_unsure():
    it = _item()
    answer = {"checks": [{"id": it.id, "verdict": "unsure", "reason": "no volume given", "tests": []}]}
    assert aa.check([it], answer)[0]["verdict"] == "unsure"


def test_a_run_keeps_to_the_days_allowance_and_checks_each_label_once(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "DAILY_CALLS", 2)
    items = [_item(id=f"SPY|5m|sr|break|short|{k}", t=float(k)) for k in range(30)]
    calls = []

    def ask(system, schema, text):
        calls.append(text)
        ids = [line[3:] for line in text.splitlines() if line.startswith("id ")]
        return SimpleNamespace(data={"checks": [{"id": i, "verdict": "valid", "reason": "r", "tests": [
            _test("11:29", "c", "<", "11:29", "level")]} for i in ids]}, model="m", provider="groq", tokens=100)

    audit = aa.Audit(tmp_path)
    done = audit.run(items, ask, date(2026, 12, 14), sleep=lambda s: None)
    assert len(calls) == 2 and done["checked"] == 2 * aa.BATCH and "allowance" in (done["stopped"] or "")
    assert "|29" in calls[0].splitlines()[0]  # newest first
    again = audit.run(items, ask, date(2026, 12, 14), sleep=lambda s: None)
    assert again["checked"] == 0  # nothing new, and today's allowance is used
    assert len(audit.results(date(2026, 12, 14))) == 2 * aa.BATCH


def test_labels_come_from_the_charts_own_code(tmp_path):
    c = Config.load("config.yaml")
    now = datetime(2026, 12, 11, 16, 30, tzinfo=TZ)
    items = aa.collect(FakeMarket(), c.scan, TZ, "SPY", "5m", now, [])
    assert items and {i.source for i in items} <= {"cdl", "qqe", "sr", "smc", "stage", "line"}
    for it in items:
        assert it.id.startswith("SPY|5m|") and it.rows and it.claim
        have = it.numbers()
        assert all((r[0], "c") in have for r in it.rows)


def test_the_tab_shows_the_check_and_starts_one(web, monkeypatch):  # noqa: F811
    page = web.get("/").text
    assert 'id="desk-audit"' in page
    r = web.get("/api/desk/audit?symbol=SPY").json()
    assert r["settings"]["symbols"] == ["SPY"] and r["tfs"] == list(aa.TFS) and r["results"] == []
    r = web.post("/api/desk/audit", json={"symbols": ["spy", "qqq"], "enabled": False}, headers={"X-Paperbot-Token": "t0k"}).json()
    assert r["settings"] == {"enabled": False, "symbols": ["SPY", "QQQ"], "tfs": list(aa.TFS)}
    started = []
    monkeypatch.setattr(aa, "run_symbols", lambda *a, **k: started.append(a[5]))
    r = web.post("/api/desk/audit/run", json={"symbol": "SPY"}, headers={"X-Paperbot-Token": "t0k"})
    assert r.status_code == 200 and r.json()["started"]
    assert web.post("/api/desk/audit/run", json={"symbol": "not a ticker"}, headers={"X-Paperbot-Token": "t0k"}).status_code == 400


def test_a_failed_test_gets_a_second_look_and_a_missing_answer_is_asked_again(tmp_path):
    items = [_item(id="a", t=2.0), _item(id="b", t=1.0)]
    asked = []

    def ask(system, schema, text):
        asked.append(system)
        if system == aa.REVIEW:  # the wrong direction, fixed
            assert "fails" in text
            return SimpleNamespace(data={"reviews": [{"id": "a", "note": "the claim says below: <", "tests": [
                _test("11:29", "c", "<", "11:29", "level")]}]}, model="m", provider="groq", tokens=10)
        ids = [line[3:] for line in text.splitlines() if line.startswith("id ")]
        out = []
        if "a" in ids:  # 12-14: "15:00 c >= line" for a break below
            out.append({"id": "a", "verdict": "valid", "reason": "r", "tests": [_test("11:29", "c", ">=", "11:29", "level")]})
        if "b" in ids and len(asked) > 2:  # no answer the first time
            out.append({"id": "b", "verdict": "valid", "reason": "r", "tests": [_test("11:29", "c", "<", "11:29", "level")]})
        return SimpleNamespace(data={"checks": out}, model="m", provider="groq", tokens=10)

    done = aa.Audit(tmp_path).run(items, ask, date(2026, 12, 14), sleep=lambda s: None)
    rows = {r["id"]: r for r in aa.Audit(tmp_path).results(date(2026, 12, 14))}
    assert rows["a"]["verdict"] == "valid" and "below" in rows["a"]["review"]
    assert rows["b"]["verdict"] == "valid" and done["checked"] == 2 and asked.count(aa.REVIEW) == 1
