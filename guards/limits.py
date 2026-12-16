"""Accepted limits: standing gaps the user accepted for a project's tests, so each new card isn't failed for them again.

File: <project>/tests/accepted-limits.md, with an `Expires: YYYY-MM-DD` line and, per limit, a `Covers:` line saying which
tests it applies to. The user approves the file once in chat; the approval is tied to its exact text and lasts until it
expires, in every session (all worktrees of one repo share it). It never approves a test: each test still needs the
user's yes. It only tells the judge which gaps are already accepted, and only for tests inside each limit's scope.
"""
import datetime, json, os, re, time

import cards

NAME = "accepted-limits.md"
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "LIMITS_TEMPLATE.md")
EXPIRES = re.compile(r"^\s*Expires:\s*(\d{4}-\d{2}-\d{2})\s*$", re.M | re.I)


def find(card_path):
    """The limits file of the card's project (None for cards outside a project's tests/cards/)."""
    parent = os.path.dirname(os.path.abspath(card_path))
    if os.path.basename(parent) != "cards" or os.path.basename(os.path.dirname(parent)) != "tests":
        return None
    f = os.path.join(os.path.dirname(parent), NAME)
    return f if os.path.isfile(f) else None


def expiry(text):
    m = EXPIRES.search(text)
    if not m:
        return None
    try:
        return datetime.date.fromisoformat(m.group(1))
    except ValueError:
        return None


def _key(path, text):
    repo = cards._repo_id(path) or os.path.dirname(os.path.abspath(path))
    return "limits\0" + repo + "\0" + cards.card_hash(text)


def status(path, text, today=None):
    """'no_expiry', 'expired', 'approved' or 'unapproved'."""
    end = expiry(text)
    if end is None:
        return "no_expiry"
    if end < (today or datetime.date.today()):
        return "expired"
    return "approved" if _key(path, text) in cards._load() else "unapproved"


def record(path, text):
    data = cards._load()
    data[_key(path, text)] = {"path": os.path.abspath(path), "t": time.strftime("%Y-%m-%dT%H:%M:%S")}
    data = dict(list(data.items())[-cards.APPROVALS_KEEP:])
    os.makedirs(os.path.dirname(cards.APPROVALS), exist_ok=True)
    tmp = f"{cards.APPROVALS}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, cards.APPROVALS)


def load(card_path):
    """(file, text, status) for the card's project, or (None, None, None) when it has no limits file."""
    f = find(card_path)
    if not f:
        return None, None, None
    with open(f, encoding="utf-8", errors="ignore") as fh:
        text = fh.read()  # whole file: any edit, anywhere in it, needs a new yes
    return f, text, status(f, text)

