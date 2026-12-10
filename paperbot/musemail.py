"""Muse's crowd digest, picked up from the owner's mailbox for the Market psychology tab.

Reddit refuses paperbot API keys (its Responsible Builder Policy has closed self-service access since 2025-11), and
Facebook groups have no API. Muse, Meta's personal agent, can read them, so on 2026-12-10 the owner set it up to email a
digest every weekday at 7:45 AM and 7:45 PM Central, just before paperbot's 8:00 and 20:00 reads, with the subject
"paperbot crowd read": one post a line as `source | time | text word for word | link`, and Muse's own summary at the
end under a "Muse summary" heading. Muse has no API, so email is the hand-off.

paperbot only reads: the mailbox is opened read-only and messages are fetched with BODY.PEEK, so nothing is marked read,
moved or deleted. The address and an app password are the owner's, in .env (MUSE_EMAIL, MUSE_EMAIL_APP_PASSWORD;
MUSE_IMAP_HOST defaults to Gmail's; MUSE_FROM, if set, only takes mail from that sender). Neither is ever logged or shown.
"""

from __future__ import annotations

import email
import imaplib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.policy import default as email_policy
from email.utils import parsedate_to_datetime
from html import unescape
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
