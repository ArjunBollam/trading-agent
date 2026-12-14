"""Muse's crowd digest, picked up from the owner's mailbox for the Market psychology tab.

Reddit refuses paperbot API keys (its Responsible Builder Policy has closed self-service access since 2025-11), and
Facebook groups have no API. Muse, Meta's personal agent, can read them, so on 2026-12-10 the owner set it up to email a
digest every weekday at 7:45 AM and 7:45 PM Central, just before paperbot's 8:00 and 20:00 reads, with the subject
"paperbot crowd read": one post a line as `source | time | text word for word | link`, and Muse's own summary at the
end under a "Muse summary" heading. Muse has no API, so email is the hand-off.

Two ways in, so the owner can pick: (1) a Claude scheduled task with the Gmail connector (the owner's choice on
2026-12-10, signing in on Google's own page) fetches the newest digest at 7:55 AM/PM Central and saves it with
`python -m paperbot.musemail save` to logs/psychology/muse-digest.json (`save`, `saved`); (2) paperbot reads the
mailbox itself over IMAP when MUSE_EMAIL and MUSE_EMAIL_APP_PASSWORD are in .env (`latest`).

Over IMAP paperbot only reads: the mailbox is opened read-only and messages are fetched with BODY.PEEK, so nothing is marked read,
moved or deleted. The address and an app password are the owner's, in .env (MUSE_EMAIL, MUSE_EMAIL_APP_PASSWORD;
MUSE_IMAP_HOST defaults to Gmail's; MUSE_FROM, if set, only takes mail from that sender). Neither is ever logged or shown.
"""

from __future__ import annotations

import email
import imaplib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.policy import default as email_policy
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from typing import Any, Callable

SUBJECT = "paperbot crowd read"
HOURS = 13  # an email older than this is the last read's, not this one's (they come 12 h apart)
MAX_POSTS = 3000
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


@dataclass
class Post:
    source: str  # as Muse wrote it: "r/wallstreetbets", "@unusual_whales replies on X"...
    when: str  # as Muse wrote it
    text: str
    link: str


class MailError(Exception):
    pass


# ---- reading the mailbox ----------------------------------------------------------------------------------------


def _since(d: datetime) -> str:
    return f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year}"  # IMAP's date, whatever the locale


def _body(msg: email.message.EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    text = part.get_content()
    if part.get_content_type() == "text/html":
        text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", text)
        text = unescape(re.sub(r"<[^>]+>", "", text))
    return text


def latest(host: str, user: str, password: str, now: datetime, sender: str = "", hours: int = HOURS,
           imap: Callable[[str], Any] = imaplib.IMAP4_SSL) -> dict | None:
    """The newest "paperbot crowd read" email of the last `hours`: {"at": datetime, "body": str}, or None."""
    since = now - timedelta(hours=hours)
    try:
        box = imap(host)
    except (OSError, imaplib.IMAP4.error) as e:
        raise MailError(f"couldn't reach {host}: {e}") from None
    try:
        try:
            box.login(user, password)
        except imaplib.IMAP4.error:
            raise MailError("the mailbox refused the sign-in: check MUSE_EMAIL and MUSE_EMAIL_APP_PASSWORD in .env "
                            "(Gmail needs an app password, not the account password)") from None
        box.select("INBOX", readonly=True)  # read-only: nothing gets marked read, moved or deleted
        crit = ["SUBJECT", f'"{SUBJECT}"', "SINCE", _since(since - timedelta(days=1))]
        if sender:
            crit += ["FROM", f'"{sender}"']
        typ, data = box.search(None, *crit)
        if typ != "OK":
            raise MailError(f"the mailbox search failed ({typ})")
        best: dict | None = None
        for num in reversed((data[0] or b"").split()[-20:]):
            typ, got = box.fetch(num, "(BODY.PEEK[])")
            raw = next((x[1] for x in got or [] if isinstance(x, tuple)), None)
            if typ != "OK" or not raw:
                continue
            msg = email.message_from_bytes(raw, policy=email_policy)
            if SUBJECT not in str(msg.get("Subject", "")).lower():
                continue
            try:
                at = parsedate_to_datetime(str(msg["Date"]))
            except (TypeError, ValueError):
                continue
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            if at < since or at > now + timedelta(minutes=10):
                continue
            if best is None or at > best["at"]:
                best = {"at": at, "body": _body(msg)}
        return best
    finally:
        try:
            box.logout()
        except Exception:  # the answer is already in hand
            pass


# ---- the digest a Claude task saved (Gmail connector) ------------------------------------------------------------

FILE = "muse-digest.json"


def save(folder: Path, at: datetime, body: str) -> Path:
    """Keep the digest the Claude task fetched: logs/psychology/muse-digest.json, {"at", "saved", "body"}."""
    if at.tzinfo is None:
        raise ValueError("the email's time needs its timezone")
    if not body.strip():
        raise ValueError("the email body is empty")
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / FILE
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps({"at": at.isoformat(), "saved": datetime.now(timezone.utc).isoformat(),
                               "body": body[:2_000_000]}))
    tmp.replace(out)
    return out


def saved(folder: Path, now: datetime, hours: int = HOURS) -> dict | None:
    """The saved digest if its email is from the last `hours`: {"at": datetime, "body": str}, else None."""
    try:
        d = json.loads((folder / FILE).read_text())
        at = datetime.fromisoformat(d["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if at.tzinfo is None or not now - timedelta(hours=hours) <= at <= now + timedelta(minutes=10):
        return None
    return {"at": at, "body": str(d.get("body") or "")}


def _parse_when(s: str) -> datetime:
    s = s.strip()
    if s.isdigit():  # epoch seconds or milliseconds, as some mail APIs give it
        n = int(s)
        return datetime.fromtimestamp(n / 1000 if n > 10**11 else n, timezone.utc)
    try:
        return parsedate_to_datetime(s)  # "Wed, 10 Dec 2026 19:45:02 -0600", as an email's Date header
    except (TypeError, ValueError):
        return datetime.fromisoformat(s.replace("Z", "+00:00"))


def main(argv: list[str] | None = None) -> int:
    """`python -m paperbot.musemail save --at "<the email's date>" --file <body.txt>` (the Claude task's hand-off), or
    `python -m paperbot.musemail check`: what the next read would take."""
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="python -m paperbot.musemail")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("save", help="save a digest email's text for the next Market psychology read")
    sv.add_argument("--at", required=True, help="the email's date, with its timezone")
    sv.add_argument("--file", required=True, help="a text file holding the email's body ('-' for stdin)")
    sub.add_parser("check", help="say what the saved digest holds")
    a = ap.parse_args(argv)
    folder = Path(__file__).resolve().parent.parent / "logs" / "psychology"
    if a.cmd == "save":
        body = sys.stdin.read() if a.file == "-" else Path(a.file).read_text()
        at = _parse_when(a.at)
        out = save(folder, at, body)
        posts, summary, skipped = parse(body)
        print(f"saved {out}: email of {at.isoformat()}, {len(posts)} posts, summary {len(summary)} characters, "
              f"{skipped} other lines left out")
        return 0
    got = saved(folder, datetime.now(timezone.utc))
    if not got:
        print(f"no digest from the last {HOURS} h in {folder / FILE}")
        return 1
    posts, summary, skipped = parse(got["body"])
    print(f"email of {got['at'].isoformat()}: {len(posts)} posts, summary {len(summary)} characters, {skipped} left out")
    return 0


# ---- reading the digest -----------------------------------------------------------------------------------------

_HEADING = re.compile(r"^[\W_]*muse summary[\W_]*$", re.I)
_BULLET = re.compile(r"^\s*(?:[-*•·]|\d{1,4}[.)])\s+")
_START = re.compile(r"^[^|]{1,80}\|[^|]{1,40}\|")
_LINK = re.compile(r"<?(https?://[^\s<>|]+)>?\.?$")


def _open(line: str) -> bool:
    """A post line still waiting for the rest of its text and its link (mail can wrap long lines)."""
    return line.count("|") >= 2 and not _LINK.search(line)


def parse(body: str) -> tuple[list[Post], str, int]:
    """The posts, Muse's own summary (what follows its "Muse summary" heading) and how many other lines were left
    out (greetings, headings, lines not in the post format)."""
    lines: list[str] = []
    summary: list[str] = []
    in_summary = False
    for raw in body.replace("\r\n", "\n").split("\n"):
        s = raw.strip()
        if _HEADING.match(s):
            in_summary = True
            continue
        if in_summary:
            summary.append(raw.rstrip())
            continue
        s = _BULLET.sub("", s)
        if not s:
            continue
        if lines and _open(lines[-1]) and not _START.match(s):
            lines[-1] += " " + s  # the rest of a wrapped post
        else:
            lines.append(s)
    posts: list[Post] = []
    skipped = 0
    for s in lines:
        parts = [p.strip() for p in s.split("|")]
        if len(parts) >= 3 and parts[0].strip("*_ ").lower() == "source":
            continue  # a header row: source | time | text | link
        if len(parts) < 3:
            skipped += 1
            continue
        m = _LINK.match(parts[-1])
        link = m.group(1) if m else ""
        text = " | ".join(parts[2:-1] if link else parts[2:]).strip().strip('"“”')
        if not text or not parts[0]:
            skipped += 1
            continue
        posts.append(Post(parts[0].strip("*_ "), parts[1], text, link))
    return posts[:MAX_POSTS], "\n".join(summary).strip()[:4000], skipped


if __name__ == "__main__":
    raise SystemExit(main())
