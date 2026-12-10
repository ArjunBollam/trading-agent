"""The Market psychology tab (paperbot/psychology.py): counting, pasted text, the schedule, the sources (with fake
HTTP), the checks on Claude's answer, and the routes."""

from __future__ import annotations

import json
from datetime import date, datetime, time, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from starlette.testclient import TestClient

from paperbot import psychology as P
from paperbot.config import PsychologyConfig

CT = ZoneInfo("America/Chicago")


class Resp:
    def __init__(self, status: int = 200, data=None, content: bytes = b"", headers: dict | None = None):
        self.status_code, self._data, self.content, self.headers = status, data, content, headers or {}
        self.text = content.decode() if content else json.dumps(data)

    def json(self):
        return self._data


class FakeHTTP:
    """Answers by URL prefix; records every call."""

    def __init__(self, routes: dict):
        self.routes, self.calls = routes, []

    def _answer(self, url: str, params=None) -> Resp:
        self.calls.append((url, params))
        for prefix, ans in self.routes.items():
            if url.startswith(prefix):
                return ans(url, params) if callable(ans) else ans
        return Resp(404, {})

    def get(self, url, params=None, headers=None, timeout=None, **kw):
        return self._answer(url, params)

    def post(self, url, data=None, headers=None, timeout=None, **kw):
        return self._answer(url, data)

    def close(self):
        pass


# ---- counting ---------------------------------------------------------------------------------------------------


def test_count_finds_bull_bear_calls_puts_and_tickers():
    c = P.count("Loading SPY 600c and $TSLA calls, bulls are back 🚀 but QQQ 480p puts too")
    assert (c["bull"], c["bear"], c["calls"], c["puts"]) == (4, 2, 2, 2)
    assert c["tickers"] == ["QQQ", "SPY", "TSLA"]


def test_count_skips_words_that_only_look_like_signals():
    c = P.count("I put money in my Reddit account, the CEO said 3pm, long time no see. DD inside, YOLO")
    assert c == {"bull": 0, "bear": 0, "calls": 0, "puts": 0, "tickers": []}
    assert P.count("$DD is not a ticker but $SOFI is")["tickers"] == ["SOFI"]


def test_tally_lean_and_tags():
    t = P.Tally()
    for text, tag in [("calls calls moon", "Bullish"), ("crash incoming", "Bearish"), ("buying puts", None),
                      ("nothing here at all", None)]:
        t.add(P.Item("stocktwits", "message", text, tag=tag))
    j = t.to_json()
    assert (j["bullish"], j["bearish"], j["neutral"]) == (1, 2, 1)
    assert j["lean"] == round((1 - 2) / 3 * 100, 1)
    assert (j["tagged_bull"], j["tagged_bear"], j["tagged_lean"]) == (1, 1, 0.0)


def test_overall_weights_wsb_double_and_leaves_news_out():
    t = lambda bull, bear: {"bullish": bull, "bearish": bear, "lean": P.Tally.lean(bull, bear), "calls": 1,  # noqa
                            "puts": 2, "tagged_bull": 0, "tagged_bear": 0, "tagged_lean": None}
    ov = P.overall({"wsb": t(30, 10), "stocks": t(10, 30), "yahoo": t(100, 0), "daytrading": t(1, 1)})
    # wsb +50 ×2, stocks -50 ×1; yahoo is news; daytrading has too little
    assert ov["lean"] == round((50 * 2 - 50) / 3, 1)
    assert {u["source"] for u in ov["used"]} == {"wsb", "stocks"}
    assert (ov["calls"], ov["puts"]) == (3, 6)  # news left out of calls and puts too


def test_stocktwits_tags_win_when_there_are_enough():
    t = {"bullish": 50, "bearish": 0, "lean": 100.0, "tagged_bull": 5, "tagged_bear": 20, "tagged_lean": -60.0}
    assert P.source_lean(t) == (-60.0, "tags")
    assert P.source_lean({**t, "tagged_bear": 5}) == (100.0, "words")


# ---- pasted text ------------------------------------------------------------------------------------------------


def test_paste_lines_leave_out_buttons_counters_and_repeats():
    text = "Reply\nShare\n3h\nu/someone\n12 points\nI think we crash tomorrow, loading puts\n" \
           "Like\nI think we crash   tomorrow, loading puts\nView more replies\n2 hours ago\nCalls are printing today boys\nok"
    assert P.paste_lines(text) == ["I think we crash tomorrow, loading puts", "Calls are printing today boys"]


def test_store_pastes(tmp_path):
    s = P.Store(tmp_path)
    now = datetime(2026, 12, 7, 15, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="pick where"):
        s.add_paste("yahoo", "some long enough text here", now)
    with pytest.raises(ValueError, match="nothing"):
        s.add_paste("fb_sot", "   ", now)
    with pytest.raises(ValueError, match="no lines"):
        s.add_paste("fb_sot", "Reply\nLike", now)
    p = s.add_paste("fb_sot", "SPY puts are going to print tomorrow\nReply", now)
    assert p["lines"] == 1 and "text" not in p
    assert s.add_paste("wsb", "WSB thread text goes here ok", now)["source"] == "wsb"  # Reddit can be pasted too
    assert len(s.pastes()) == 2
    assert s.delete_paste(p["id"]) and not s.delete_paste(p["id"])
    assert len(P.fresh_pastes(s.pastes(), now.replace(day=9), 36)) == 0


# ---- the schedule -----------------------------------------------------------------------------------------------


def test_due_at_each_time_and_made_up_after_sleep():
    times = [time(8), time(20)]
    at = lambda d, h, m=0: datetime(2026, 12, d, h, m, tzinfo=CT)  # noqa: E731
    assert P.due(at(7, 9), None, times, CT)
    assert not P.due(at(7, 9), {"at": at(7, 8, 1).isoformat()}, times, CT)
    assert P.due(at(7, 20, 1), {"at": at(7, 8, 1).isoformat()}, times, CT)
    assert P.due(at(8, 7), {"at": at(7, 8, 1).isoformat()}, times, CT)  # slept through 20:00: made up
    assert not P.due(at(8, 7), {"at": at(7, 20, 5).isoformat()}, times, CT)
    assert P.next_slot(at(7, 21), times, CT) == at(8, 8)
    assert P.last_slot(at(7, 7), times, CT) == at(6, 20)


# ---- the sources ------------------------------------------------------------------------------------------------


def _msg(i, body, tag=None):
    return {"id": i, "body": body, "created_at": f"2026-12-07T15:{i % 60:02d}:00Z",
            "entities": {"sentiment": {"basic": tag} if tag else None}, "likes": {"total": i}}


def test_stocktwits_pages_through_the_cursor_and_keeps_tags():
    def stream(url, params):
        if "max=" in url:
            return Resp(200, {"messages": [_msg(1, "old one, puts", "Bearish")], "cursor": {"more": False}})
        return Resp(200, {"messages": [_msg(3, "calls!", "Bullish"), _msg(2, "meh")], "cursor": {"more": True, "max": 2}})

    http = FakeHTTP({"https://api.stocktwits.com/api/2/streams/": stream})
    items, note, calls = P.stocktwits(http, ["SPY"], 3)
    assert [i.tag for i in items] == ["Bullish", None, "Bearish"]  # the trending stream repeats them: kept once
    assert calls == 3 and "3 messages" in note  # SPY: 2 pages; trending: 1 (half the pages)


def test_cboe_skips_days_not_published():
    def day(url, params):
        if "2026-12-06" in url or "2026-12-05" in url:
            return Resp(403, {})
        return Resp(200, {"ratios": [{"name": "TOTAL PUT/CALL RATIO", "value": "0.91"},
                                     {"name": "EQUITY PUT/CALL RATIO", "value": "0.64"}]})

    rows, note, _ = P.cboe(FakeHTTP({"https://cdn.cboe.com/": day}), date(2026, 12, 6), days=2)
    assert [r["date"] for r in rows] == ["2026-12-04", "2026-12-03"]
    assert rows[0]["total"] == 0.91 and rows[0]["equity"] == 0.64


def test_rss_headlines():
    xml = b"""<?xml version="1.0"?><rss><channel><item><title>Stocks &amp; bonds fall</title>
      <description>&lt;p&gt;Markets slid on Friday&lt;/p&gt;</description><pubDate>Fri, 04 Dec 2026 21:00:00 GMT</pubDate></item>
      <item><title></title></item></channel></rss>"""
    items, note, _ = P.rss(FakeHTTP({"https://x": Resp(200, content=xml)}), "yahoo", "https://x/feed")
    assert [i.text for i in items] == ["Stocks & bonds fall. Markets slid on Friday"] and note == "1 headlines"


def _comment(cid, body, replies=None):
    return {"kind": "t1", "data": {"id": cid, "body": body, "score": 5, "created_utc": 1.0,
                                   "replies": {"data": {"children": replies or []}} if replies else ""}}


def test_reddit_reads_every_comment_including_load_more():
    calls = []

    def oauth(url, params):
        calls.append(url)
        if url.endswith("/r/wallstreetbets/hot"):
            return Resp(200, {"data": {"children": [{"data": {"id": "p1", "title": "Daily thread", "selftext": "",
                                                              "score": 10, "num_comments": 5}}]}})
        if url.endswith("/comments/p1"):
            return Resp(200, [{}, {"data": {"children": [
                _comment("c1", "SPY puts printing", [_comment("c2", "calls are dead")]),
                _comment("c3", "[deleted]"),
                {"kind": "more", "data": {"children": ["c4", "c5"]}}]}}])
        if url.endswith("/api/morechildren"):
            return Resp(200, {"json": {"data": {"things": [_comment("c4", "bulls r fuk"), _comment("c5", "moon soon")]}}})
        return Resp(404, {})

    http = FakeHTTP({"https://www.reddit.com/api/v1/access_token": Resp(200, {"access_token": "tok"}),
                     "https://oauth.reddit.com": oauth})
    r = P.Reddit(http, "id", "secret", "me", sleep=lambda s: None)
    items, note = r.subreddit("wsb", "wallstreetbets", 5)
    assert [i.text for i in items if i.kind == "comment"] == ["SPY puts printing", "calls are dead", "bulls r fuk",
                                                              "moon soon"]
    assert "1 hot posts, 4 comments read (Reddit counts 5" in note
    assert r.ua == "macos:paperbot-sentiment:1.0 (by /u/me)"


def test_reddit_stops_at_its_request_budget_and_says_so():
    def oauth(url, params):
        if url.endswith("/hot"):
            return Resp(200, {"data": {"children": [{"data": {"id": "p1", "title": "t", "num_comments": 300}}]}})
        if url.endswith("/comments/p1"):
            return Resp(200, [{}, {"data": {"children": [{"kind": "more", "data": {"children": [
                f"x{i}" for i in range(250)]}}]}}])
        return Resp(200, {"json": {"data": {"things": []}}})

    http = FakeHTTP({"https://www.reddit.com/api/v1/access_token": Resp(200, {"access_token": "tok"}),
                     "https://oauth.reddit.com": oauth})
    r = P.Reddit(http, "id", "secret", max_requests=4, sleep=lambda s: None)  # token, hot, thread, one more
    _, note = r.subreddit("wsb", "wallstreetbets", 1)
    assert "about 150 not read" in note


def test_reddit_refused_keys():
    http = FakeHTTP({"https://www.reddit.com/api/v1/access_token": Resp(401, {"error": 401})})
    with pytest.raises(P.SourceError, match="refused the API keys"):
        P.Reddit(http, "id", "bad").get("/r/stocks/hot")


# ---- Claude's answer is checked ---------------------------------------------------------------------------------


def test_check_drops_made_up_quotes_sources_and_percentages():
    texts = {"wsb": ["SPY puts printing", "calls are dead"], "stocktwits": ["bulls back"]}
    data = "prompt with ratio 0.91 and lean 41.2%"
    answer = {"mood": "bearish", "headline": "Bears lead", "summary": "Bears lead. 80% are bearish. 41.2% lean.",
              "calls_vs_puts": "Puts talk", "contrarian": "History says...",
              "psychology": [{"name": "fear", "text": "Puts everywhere", "quote": "SPY  PUTS printing", "source": "wsb"},
                             {"name": "greed", "text": "Calls", "quote": "to the moon forever", "source": "fb_sot"}],
              "sources": [{"source": "wsb", "lean": "bearish", "note": "puts"},
                          {"source": "fb_sot", "lean": "bullish", "note": "made up"}],
              "themes": [{"topic": "SPY", "text": "Lots of SPY. 55% hold it."}]}
    out, dropped = P.check(answer, texts, data)
    assert out["summary"] == "Bears lead. 41.2% lean."
    assert out["psychology"][0]["quote"] == "SPY  PUTS printing"  # case and spaces don't matter
    assert out["psychology"][1]["quote"] == "" and out["psychology"][1]["source"] == ""
    assert [s["source"] for s in out["sources"]] == ["wsb"]
    assert out["themes"][0]["text"] == "Lots of SPY."
    assert dropped == 4


# ---- one whole read ---------------------------------------------------------------------------------------------


class FakeClaude:
    def __init__(self):
        self.asked = None
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.asked = kw
        answer = {"mood": "mixed", "headline": "Split crowd", "summary": "Split.", "calls_vs_puts": "Even.",
                  "psychology": [{"name": "fear", "text": "worry", "quote": "we crash tomorrow, loading puts",
                                  "source": "fb_sot"}],
                  "sources": [{"source": "fb_sot", "lean": "bearish", "note": "puts"}], "themes": [],
                  "contrarian": "History."}
        return SimpleNamespace(stop_reason="end_turn", model="claude-opus-5-5",
                               content=[SimpleNamespace(type="text", text=json.dumps(answer))],
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0,
                                                     cache_creation_input_tokens=0))


def _web_http():
    return FakeHTTP({
        "https://api.stocktwits.com/": Resp(200, {"messages": [_msg(1, "SPY calls", "Bullish")], "cursor": {}}),
        "https://cdn.cboe.com/": Resp(200, {"ratios": [{"name": "TOTAL PUT/CALL RATIO", "value": "0.91"}]}),
        "https://feeds.finance.yahoo.com/": Resp(200, content=b"<rss><channel><item><title>Fed day</title></item></channel></rss>"),
        "https://www.benzinga.com/": Resp(500, {}),
    })


def test_a_whole_read_without_reddit_keys(tmp_path):
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-test\n")
    cfg = SimpleNamespace(psychology=PsychologyConfig())
    store = P.Store(tmp_path / "logs")
    now = datetime(2026, 12, 7, 14, tzinfo=timezone.utc)
    store.add_paste("fb_sot", "I think we crash tomorrow, loading puts\nReply", now)
    claude = FakeClaude()
    r = P.read_all(cfg, tmp_path, store, now=now, http=_web_http(), claude=claude)
    st = r["status"]
    assert st["stocktwits"]["state"] == "ok" and st["cboe"]["state"] == "ok" and st["yahoo"]["state"] == "ok"
    assert st["benzinga"]["state"] == "error"  # one source failing doesn't stop the rest
    assert st["wsb"]["state"] == "needs_keys" and "REDDIT_CLIENT_ID" in st["wsb"]["note"]
    assert st["fb_sot"]["state"] == "pasted" and st["fb_sot"]["note"].startswith("1 lines from 1 paste")
    assert st["fb_trendspider"]["state"] == "paste"
    assert r["tallies"]["fb_sot"]["bearish"] == 1 and r["cboe"][0]["total"] == 0.91
    assert r["summary"]["psychology"][0]["quote"] == "we crash tomorrow, loading puts" and r["dropped"] == 0
    assert r["usd"] == round((1000 * 4 + 200 * 20) / 1e6, 4)
    assert "=== fb_sot" in claude.asked["messages"][0]["content"]
    assert "place" in claude.asked["system"][0]["text"]  # told never to suggest orders
    assert store.latest()["at"] == r["at"] and len(store.history()) == 1
    assert store.status()["running"] is False


def test_a_read_without_an_anthropic_key_still_counts(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    cfg = SimpleNamespace(psychology=PsychologyConfig())
    r = P.read_all(cfg, tmp_path, P.Store(tmp_path / "logs"), now=datetime(2026, 12, 7, 14, tzinfo=timezone.utc),
                   http=_web_http())
    assert r["summary"] is None and "ANTHROPIC_API_KEY" in r["summary_error"]
    assert r["tallies"]["stocktwits"]["items"] == 1


# ---- the routes -------------------------------------------------------------------------------------------------


def test_the_market_psychology_routes(tmp_path, monkeypatch):
    import yaml

    from paperbot.web.server import create_app

    base = yaml.safe_load((Path(__file__).resolve().parents[1] / "config.yaml").read_text())
    base["log_dir"] = str(tmp_path / "logs")
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(base))
    started = []
    monkeypatch.setattr(P, "start", lambda *a, **k: started.append(a) or True)
    web = TestClient(create_app(tmp_path / "config.yaml", token="t0k"), base_url="http://127.0.0.1")
    post = lambda url, body: web.post(url, json=body, headers={"X-Paperbot-Token": "t0k"})  # noqa: E731
    page = web.get("/")
    assert 'data-tab="psychology"' in page.text and "psychology.js" in page.text
    v = web.get("/api/psychology").json()
    assert v["latest"] is None and v["status"]["running"] is False and v["next"]
    assert [s["id"] for s in v["sources"]][:2] == ["wsb", "fb_sot"]
    assert web.post("/api/psychology/paste", json={"source": "fb_sot", "text": "x y z w"}).status_code == 403
    p = post("/api/psychology/paste", {"source": "fb_sot", "text": "SPY puts will print this week"}).json()
    assert p["lines"] == 1
    assert post("/api/psychology/paste", {"source": "nope", "text": "SPY puts will print this week"}).status_code == 400
    v = web.get("/api/psychology").json()
    assert v["pastes"][0]["preview"] == "SPY puts will print this week" and v["pastes"][0]["counts"]
    assert "text" not in v["pastes"][0]
    assert post(f"/api/psychology/paste/{p['id']}/delete", {}).json() == {"deleted": True}
    assert post(f"/api/psychology/paste/{p['id']}/delete", {}).status_code == 404
    assert post("/api/psychology/refresh", {}).json() == {"started": True} and len(started) == 1
