"""The Insider sells tab (paperbot/insiders.py): reading Form 4s, checking prices, the day's totals, and its API."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import pytest
import yaml
from starlette.testclient import TestClient

from paperbot import insiders
from paperbot.insiders import EASTERN, Edgar, Insiders, Line, check, days, parse, summary
from paperbot.web.server import create_app

DAY = date(2026, 12, 8)


def form4(symbol="SPOT", owner="Soderstrom Gustav", cik="0001234", title="Co-Chief Executive Officer", rows=(),
          plan_box=False, director=False, ten=False, notes=None) -> str:
    """A Form 4 like EDGAR's: rows are (code, date, shares, price, footnote ids)."""
    tx = "".join(f"""
        <nonDerivativeTransaction>
            <securityTitle><value>Ordinary Shares</value></securityTitle>
            <transactionDate><value>{d}</value></transactionDate>
            <transactionCoding><transactionFormType>4</transactionFormType><transactionCode>{code}</transactionCode></transactionCoding>
            <transactionAmounts>
                <transactionShares><value>{shares}</value>{"".join(f'<footnoteId id="{f}"/>' for f in fns)}</transactionShares>
                <transactionPricePerShare><value>{price}</value></transactionPricePerShare>
                <transactionAcquiredDisposedCode><value>{"D" if code in "SF" else "A"}</value></transactionAcquiredDisposedCode>
            </transactionAmounts>
            <postTransactionAmounts><sharesOwnedFollowingTransaction><value>1000</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
            <ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature>
        </nonDerivativeTransaction>""" for code, d, shares, price, fns in rows)
    foot = "".join(f'<footnote id="{k}">{v}</footnote>' for k, v in (notes or {}).items())
    return f"""<?xml version="1.0"?>
<ownershipDocument>
    <documentType>4</documentType>
    <issuer><issuerCik>0001639920</issuerCik><issuerName>Spotify Technology S.A.</issuerName>
        <issuerTradingSymbol>{symbol}</issuerTradingSymbol></issuer>
    <reportingOwner>
        <reportingOwnerId><rptOwnerCik>{cik}</rptOwnerCik><rptOwnerName>{owner}</rptOwnerName></reportingOwnerId>
        <reportingOwnerRelationship><isDirector>{int(director)}</isDirector><isOfficer>{int(bool(title))}</isOfficer>
            <isTenPercentOwner>{int(ten)}</isTenPercentOwner><isOther>0</isOther><officerTitle>{title}</officerTitle>
        </reportingOwnerRelationship>
    </reportingOwner>
    <aff10b5One>{int(plan_box)}</aff10b5One>
    <nonDerivativeTable>{tx}</nonDerivativeTable>
    <footnotes>{foot}</footnotes>
</ownershipDocument>"""


def test_parse_keeps_sales_and_purchases_and_counts_the_rest():
    xml = form4(rows=[("S", "2026-12-08", 5277, 643.5, ["F1"]), ("P", "2026-12-07", 100, 640, []),
                      ("M", "2026-12-08", 1000, 0, []), ("F", "2026-12-08", 300, 641, []), ("F", "2026-12-08", 20, 641, [])],
                notes={"F1": "Sold under a Rule 10b5-1 trading plan adopted on May 1, 2026."}, director=True)
    lines, others = parse(xml, "0001-26-1", "https://x/a.xml", "4", "2026-12-08")
    assert [(ln.code, ln.shares, ln.price, ln.traded) for ln in lines] == [("S", 5277, 643.5, "2026-12-08"), ("P", 100, 640, "2026-12-07")]
    assert others == {"M": 1, "F": 2}
    s = lines[0]
    assert s.symbol == "SPOT" and s.owner == "Soderstrom Gustav" and s.owner_cik == "1234"
    assert s.role == "Director, Co-Chief Executive Officer" and s.plan and not lines[1].plan  # the footnote is only on the sale
    assert s.value == 5277 * 643.5 and s.direct and s.owned_after == 1000


def test_the_form_s_10b5_1_box_marks_every_line_and_no_ticker_is_blank():
    lines, _ = parse(form4(symbol="NONE", plan_box=True, rows=[("S", "2026-12-08", 10, 5, []), ("S", "2026-12-08", 10, 5, [])]),
                     "a", "u", "4", "2026-12-08")
    assert all(ln.plan for ln in lines) and {ln.symbol for ln in lines} == {""}


def test_price_check_is_the_day_s_low_to_high_with_1_percent():
    ln = Line("a", "u", "4", "2026-12-08", "JCAP", "Jefferson", "1", "JCF", "2", "10% owner", "2026-12-08", "S", 6_000_000, 18.48,
              None, True, False)
    check(ln, {"JCAP|2026-12-08": [19.07, 19.52]})
    assert ln.checked is False  # an offering below the day's low: not counted
    ln.price = 19.07 * 0.995
    check(ln, {"JCAP|2026-12-08": [19.07, 19.52]})
    assert ln.checked is True
    check(ln, {})
    assert ln.checked is None and ln.low is None


class FakeSource:
    def __init__(self, docs: dict[str, str], forms: dict[str, str] | None = None):
        self.docs, self.forms, self.reads, self.broken = docs, forms or {}, [], set()

    def listed(self, day):
        return [(adsh, f"https://sec/{adsh}.xml", self.forms.get(adsh, "4")) for adsh in self.docs]

    def document(self, url):
        adsh = url.rsplit("/", 1)[1][:-4]
        self.reads.append(adsh)
        if adsh in self.broken:
            raise OSError("timed out")
        return self.docs[adsh]


class FakePrices:
    def __init__(self, ranges):
        self.ranges_, self.asked = ranges, []

    def ranges(self, symbols, start, end):
        self.asked.append(sorted(symbols))
        return {k: v for k, v in self.ranges_.items() if k[0] in symbols}


def _reader(tmp_path, docs, forms=None, at=datetime(2026, 12, 8, 18, 0, tzinfo=EASTERN)):
    clock = {"now": at}
    prices = FakePrices({("SPOT", "2026-12-08"): (636.91, 649.02), ("KR", "2026-12-07"): (70.11, 71.84),
                         ("JCAP", "2026-12-08"): (19.07, 19.52)})
    src = FakeSource(docs, forms)
    it = Insiders(src, prices, tmp_path / "insiders", now=lambda: clock["now"], background=False)
    return it, src, prices, clock


DOCS = {
    "spot": form4(rows=[("S", "2026-12-08", 5277, 643.5, []), ("S", "2026-12-08", 3972, 645.58, [])], plan_box=True),
    "kr": form4(symbol="KR", owner="COSSET YAEL", cik="22", title="Executive Vice President",
                rows=[("S", "2026-12-07", 83037, 70.717, [])]),
    "jcap": form4(symbol="JCAP", owner="JCF IV", cik="33", title="", ten=True, rows=[("S", "2026-12-08", 6_000_000, 18.48, [])]),
    "buy": form4(symbol="KR", owner="Board Member", cik="44", title="", director=True, rows=[("P", "2026-12-07", 1000, 71, [])]),
    "otc": form4(symbol="ZZZZ", owner="Small Fry", cik="55", rows=[("S", "2026-12-08", 100, 3, [])]),
    "amend": form4(owner="Soderstrom Gustav", rows=[("S", "2026-12-08", 9_999, 640, [])]),
}


def test_a_day_s_totals_count_only_checked_lines_and_list_the_rest_apart(tmp_path):
    it, src, prices, _ = _reader(tmp_path, DOCS, forms={"amend": "4/A"})
    v = it.view(DAY)
    sell, buy = v["sell"], v["buy"]
    spot = 5277 * 643.5 + 3972 * 645.58
    kr = 83037 * 70.717
    assert sell["lines"] == 3 and sell["insiders"] == 2 and sell["companies"] == 2
    assert sell["value"] == pytest.approx(spot + kr, abs=0.01)
    assert sell["plan_value"] == pytest.approx(spot, abs=0.01)
    assert sell["unchecked"] == 2 and sell["outside"] == 1  # JCAP below the day's low; ZZZZ has no candle
    assert [g["symbol"] for g in sell["top"]] == ["SPOT", "KR"]
    assert sell["top"][0]["shares"] == 9249 and sell["top"][0]["plan"] == "all" and sell["top"][0]["lines"] == 2
    assert [(g["symbol"], g["outside"]) for g in sell["held_out"]] == [("JCAP", 1), ("ZZZZ", 0)]
    assert sell["headline"] == "3 sales by 2 insiders at 2 companies, $11.8M across the lines whose price we could check."
    assert buy["lines"] == 1 and buy["value"] == 71000
    assert v["amended"] == 1 and v["filings"] == 5  # the 4/A isn't counted
    kr_row = next(c for c in v["companies"] if c["symbol"] == "KR")
    assert kr_row["sold"] == pytest.approx(kr, abs=0.01) and kr_row["bought"] == 71000 and kr_row["buyers"] == 1
    assert next(c for c in v["companies"] if c["symbol"] == "JCAP")["sold_shares"] == 0  # unchecked shares aren't in it
    saved = json.loads((tmp_path / "insiders" / "2026-12-08.json").read_text())
    assert set(saved["filings"]) == set(DOCS) and not saved["complete"]  # EDGAR still open for the day


def test_a_day_is_read_again_only_for_new_filings_and_is_final_after_edgar_closes(tmp_path):
    docs = {"spot": DOCS["spot"]}
    it, src, prices, clock = _reader(tmp_path, docs)
    it.view(DAY)
    assert src.reads == ["spot"]
    clock["now"] = datetime(2026, 12, 8, 18, 5, tzinfo=EASTERN)
    assert not it.due(DAY) and not it.read(DAY)  # read 5 minutes ago
    docs["kr"] = DOCS["kr"]
    clock["now"] = datetime(2026, 12, 8, 22, 31, tzinfo=EASTERN)
    it.view(DAY)
    assert src.reads == ["spot", "kr"]  # only the new filing
    assert prices.asked == [["SPOT"], ["KR"]]  # a day's candle is asked for once
    assert it.stored(DAY)["complete"]
    clock["now"] = datetime(2026, 12, 9, 12, 0, tzinfo=EASTERN)
    assert not it.read(DAY, force=True)  # never again
    again = Insiders(src, prices, tmp_path / "insiders", now=lambda: clock["now"], background=False)
    assert again.view(DAY)["sell"]["lines"] == 3 and src.reads == ["spot", "kr"]  # from disk


def test_a_filing_that_fails_is_tried_again_and_keeps_the_day_open(tmp_path):
    it, src, _, clock = _reader(tmp_path, {"spot": DOCS["spot"], "kr": DOCS["kr"]},
                                at=datetime(2026, 12, 8, 23, 0, tzinfo=EASTERN))
    src.broken = {"kr"}
    v = it.view(DAY)
    assert v["failed"] == 1 and not v["complete"] and v["sell"]["lines"] == 2
    src.broken = set()
    assert it.read(DAY, force=True)
    v = it.view(DAY)
    assert v["failed"] == 0 and v["complete"] and v["sell"]["lines"] == 3


def test_a_listing_error_is_kept_for_the_tab(tmp_path):
    it, src, _, _ = _reader(tmp_path, {})
    src.listed = lambda day: (_ for _ in ()).throw(OSError("403 Forbidden"))
    v = it.view(DAY)
    assert v["error"] == "OSError: 403 Forbidden" and v["read"]


def test_no_prices_means_nothing_counted_and_the_day_stays_open(tmp_path):
    it = Insiders(FakeSource({"spot": DOCS["spot"]}), None, tmp_path, background=False,
                  now=lambda: datetime(2026, 12, 9, 1, 0, tzinfo=EASTERN))
    v = it.view(DAY)
    assert v["sell"]["value"] == 0 and v["sell"]["unchecked"] == 2 and not v["complete"] and not v["prices"]


def test_weekends_and_future_days_aren_t_read(tmp_path):
    it, src, _, _ = _reader(tmp_path, DOCS)
    assert not it.read(date(2026, 12, 6)) and not it.read(date(2026, 12, 9))
    assert src.reads == []


def test_days_offered_skip_weekends_and_today_before_6am():
    assert days(datetime(2026, 12, 8, 5, 59, tzinfo=EASTERN), 3) == ["2026-12-07", "2026-12-04", "2026-12-03"]
    assert days(datetime(2026, 12, 8, 6, 0, tzinfo=EASTERN), 2) == ["2026-12-08", "2026-12-07"]


def test_edgar_listing_pages_and_keeps_only_each_filing_s_form_xml():
    def hit(adsh, name, ftype="4", day="2026-12-08", form="4"):
        return {"_id": f"{adsh}:{name}", "_source": {"file_type": ftype, "file_date": day, "ciks": ["0002161365", "0001698991"], "form": form}}

    pages = [
        {"hits": {"total": {"value": 103}, "hits": [hit(f"0000-26-{i:03}", "form4.xml") for i in range(97)]
                  + [hit("0000-26-000", "form4.xml"), hit("0000-26-900", "ex24.htm", "EX-24"), hit("0000-26-901", "f.xml", day="2026-12-07")]}},
        {"hits": {"total": {"value": 103}, "hits": [hit("0000-26-500", "wk-form4_1.xml", form="4/A")]}},
    ]
    e = Edgar(agent="test agent", rate=1000)
    asked = []
    e._get = lambda url: (asked.append(url), json.dumps(pages[len(asked) - 1]).encode())[1]
    out = e.listed(DAY)
    assert len(out) == 98 and "from=100" in asked[1] and len(asked) == 2
    assert out[-1] == ("0000-26-500", "https://www.sec.gov/Archives/edgar/data/2161365/000026500/wk-form4_1.xml", "4/A")


def test_edgar_sends_the_owner_s_user_agent(monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Jane Doe jane@example.com")
    assert Edgar().agent == "Jane Doe jane@example.com"
    monkeypatch.delenv("SEC_USER_AGENT")
    assert Edgar().agent == insiders.AGENT


@pytest.fixture
def web(tmp_path, monkeypatch):
    base = yaml.safe_load(Path("config.yaml").read_text())
    base["log_dir"] = str(tmp_path / "logs")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(base))
    it, src, _, _ = _reader(tmp_path, DOCS, at=datetime.now(EASTERN))
    monkeypatch.setitem(insiders._held, "it", it)
    client = TestClient(create_app(path, token="t0k"), base_url="http://127.0.0.1")
    client.src = src
    return client


def test_the_tab_s_api(web):
    day = days(datetime.now(EASTERN))[1]
    r = web.get(f"/api/insiders?day={day}")
    assert r.status_code == 200
    d = r.json()
    assert d["day"] == day and len(d["days"]) == insiders.DAYS and d["filings"] == 6
    assert next(x for x in d["days"] if x["day"] == day)["read"]
    assert web.get("/api/insiders?day=1999-01-04").status_code == 400
    assert web.post("/api/insiders/refresh", json={"day": day}).status_code == 403  # needs the page's token
    ok = web.post("/api/insiders/refresh", json={"day": day}, headers={"X-Paperbot-Token": "t0k"})
    assert ok.status_code in (200, 400)  # 400 once EDGAR has closed for the day
