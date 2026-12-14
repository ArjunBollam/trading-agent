"""Muse's emailed crowd digest (paperbot/musemail.py) and how Market psychology counts it (psychology.muse_read)."""

from __future__ import annotations

import imaplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from types import SimpleNamespace

from test_psychology import FakeClaude, _web_http

from paperbot import musemail as M
from paperbot import psychology as P
from paperbot.config import PsychologyConfig

NOW = datetime(2026, 12, 11, 1, 0, tzinfo=timezone.utc)  # Thu Dec 10, 20:00 ET

DIGEST = """Here is tonight's paperbot crowd read.

source | time | text | link
- r/wallstreetbets | 7:31 PM | SPY puts printing, we crash tomorrow | https://www.reddit.com/r/wallstreetbets/comments/a1
- r/options | 7:12 PM | Bought 700c for Friday, bulls are back | https://www.reddit.com/r/options/comments/b2
3. @unusual_whales replies on X | 6:58 PM | Loading NVDA calls, this one is
going to rip | <https://x.com/unusual_whales/status/3>
WSB | 7:40 PM | "bearish into CPI" | https://www.reddit.com/r/wallstreetbets/comments/c4
just a stray line

**Muse summary**
Mostly bearish on SPY after today's drop; NVDA call buyers stand out.
"""


def mail(body: str, at: datetime, subject: str = "paperbot crowd read") -> bytes:
    m = EmailMessage()
    m["Subject"], m["Date"], m["From"], m["To"] = subject, format_datetime(at), "sender@example.com", "inbox@example.com"
    m.set_content(body)
    return bytes(m)


class FakeIMAP:
    """A mailbox: records what was asked, refuses a wrong password, and fails if anything would change a message."""

    def __init__(self, messages: list[bytes], password: str = "app-pw"):
        self.messages, self.password, self.calls = messages, password, []

    def __call__(self, host):
        self.calls.append(("connect", host))
        return self

    def login(self, user, password):
        if password != self.password:
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")

    def select(self, box, readonly=False):
        assert readonly, "the mailbox must be opened read-only"
        self.calls.append(("select", box))

    def search(self, charset, *crit):
        self.calls.append(("search", crit))
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.messages)))]

    def fetch(self, num, what):
        assert "PEEK" in what, "fetching without PEEK would mark the email read"
        return "OK", [(b"1 (BODY[] {n})", self.messages[int(num) - 1]), b")"]

    def store(self, *a):
        raise AssertionError("nothing may change a message")

    def logout(self):
        self.calls.append(("logout",))


def test_parse_reads_posts_wrapped_lines_and_the_summary():
    posts, summary, skipped = M.parse(DIGEST)
    assert [(p.source, p.text) for p in posts] == [
        ("r/wallstreetbets", "SPY puts printing, we crash tomorrow"),
        ("r/options", "Bought 700c for Friday, bulls are back"),
        ("@unusual_whales replies on X", "Loading NVDA calls, this one is going to rip"),  # wrapped in the mail
        ("WSB", "bearish into CPI"),
    ]
    assert posts[2].link == "https://x.com/unusual_whales/status/3" and posts[0].when == "7:31 PM"
    assert summary == "Mostly bearish on SPY after today's drop; NVDA call buyers stand out."
    assert skipped == 2  # the greeting and the stray line; the header row isn't counted


def test_latest_takes_the_newest_digest_read_only():
    old = mail("r/stocks | 7:30 AM | old | https://r/1", NOW - timedelta(hours=14))  # last read's: too old
    other = mail("r/stocks | 7:30 PM | not it | https://r/2", NOW - timedelta(minutes=20), subject="Lunch?")
    new = mail(DIGEST, NOW - timedelta(minutes=15))
    box = FakeIMAP([old, new, other])
    got = M.latest("imap.example.com", "inbox@example.com", "app-pw", NOW, imap=box)
    assert got["at"] == NOW - timedelta(minutes=15) and "crash tomorrow" in got["body"]
    search = next(c for c in box.calls if c[0] == "search")[1]
    assert search[:2] == ("SUBJECT", '"paperbot crowd read"') and ("logout",) in box.calls
    assert M.latest("imap.example.com", "u", "app-pw", NOW, imap=FakeIMAP([old])) is None


def test_a_wrong_app_password_says_what_to_fix():
    try:
        M.latest("imap.example.com", "u", "wrong", NOW, imap=FakeIMAP([]))
    except M.MailError as e:
        assert "MUSE_EMAIL_APP_PASSWORD" in str(e) and "wrong" not in str(e)
    else:
        raise AssertionError("expected MailError")


def test_muse_posts_count_under_their_subreddits_and_the_summary_stays_apart(tmp_path):
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-test\nMUSE_EMAIL=inbox@example.com\nMUSE_EMAIL_APP_PASSWORD=app-pw\n")
    cfg = SimpleNamespace(psychology=PsychologyConfig())
    claude = FakeClaude()
    r = P.read_all(cfg, tmp_path, P.Store(tmp_path / "logs"), now=NOW, http=_web_http(), claude=claude,
                   muse_imap=FakeIMAP([mail(DIGEST, NOW - timedelta(minutes=15))]))
    st, t = r["status"], r["tallies"]
    assert t["wsb"]["items"] == 2 and t["wsb"]["bearish"] == 2  # "WSB" and "r/wallstreetbets" both
    assert st["wsb"]["state"] == "muse" and "Muse's email of Thu 19:45 ET" in st["wsb"]["note"]
    assert t["muse"]["items"] == 2 and t["muse"]["bullish"] == 2  # r/options and the X replies
    assert st["muse"]["state"] == "ok" and st["muse"]["note"].startswith("4 posts in Muse's email of Thu 19:45 ET")
    assert r["muse"]["summary"].startswith("Mostly bearish") and r["muse"]["posts"] == 4
    sent = claude.asked["messages"][0]["content"]
    assert "Muse's own summary" in sent and "never quote it as theirs" in sent
    assert "inbox@example.com" not in str(r) and "app-pw" not in str(r)  # never shown or saved


def test_muse_not_set_up_or_no_email_yet(tmp_path):
    cfg = SimpleNamespace(psychology=PsychologyConfig())
    r = P.read_all(cfg, tmp_path, P.Store(tmp_path / "logs"), now=NOW, http=_web_http())
    assert r["status"]["muse"]["state"] == "setup" and "MUSE_EMAIL" in r["status"]["muse"]["note"]
    (tmp_path / ".env").write_text("MUSE_EMAIL=inbox@example.com\nMUSE_EMAIL_APP_PASSWORD=app-pw\n")
    r = P.read_all(cfg, tmp_path, P.Store(tmp_path / "logs"), now=NOW, http=_web_http(), muse_imap=FakeIMAP([]))
    assert r["status"]["muse"]["state"] == "none" and r["status"]["wsb"]["state"] == "needs_keys"
    r = P.read_all(cfg, tmp_path, P.Store(tmp_path / "logs"), now=NOW, http=_web_http(),
                   muse_imap=FakeIMAP([], password="other"))
    assert r["status"]["muse"]["state"] == "error" and "app password" in r["status"]["muse"]["note"]


def test_a_digest_saved_by_the_claude_task_is_read_without_any_mailbox_keys(tmp_path):
    """The owner's way (2026-12-10): a Claude task with the Gmail connector saves the digest; no password in .env."""
    cfg = SimpleNamespace(psychology=PsychologyConfig())
    store = P.Store(tmp_path / "logs")
    M.save(store.dir, NOW - timedelta(minutes=10), DIGEST)
    r = P.read_all(cfg, tmp_path, store, now=NOW, http=_web_http())
    assert r["status"]["muse"]["state"] == "ok" and r["muse"]["posts"] == 4 and r["tallies"]["wsb"]["items"] == 2
    assert "Thu 19:50 ET" in r["status"]["muse"]["note"]
    later = NOW + timedelta(hours=14)  # the next read, with no new digest: the old one isn't counted again
    r = P.read_all(cfg, tmp_path, store, now=later, http=_web_http())
    assert r["status"]["muse"]["state"] == "none" and "muse" not in r["tallies"]


def test_the_save_command_takes_the_emails_date_header(tmp_path, monkeypatch, capsys):
    body = tmp_path / "body.txt"
    body.write_text(DIGEST)
    monkeypatch.setattr(M, "__file__", str(tmp_path / "paperbot" / "musemail.py"))
    assert M.main(["save", "--at", "Wed, 10 Dec 2026 19:45:02 -0600", "--file", str(body)]) == 0
    assert "4 posts" in capsys.readouterr().out
    got = M.saved(tmp_path / "logs" / "psychology", NOW + timedelta(hours=1))
    assert got["at"] == datetime(2026, 12, 11, 1, 45, 2, tzinfo=timezone.utc) and "crash tomorrow" in got["body"]
    try:
        M.save(tmp_path, datetime(2026, 12, 10, 19, 45), DIGEST)  # no timezone: refused
    except ValueError:
        pass
    else:
        raise AssertionError("a time without its timezone must be refused")
