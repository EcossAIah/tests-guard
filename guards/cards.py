"""Test cards: where they live, how an action names one, and which ones the user approved.

An approval is tied to the card's exact text (sha256) and to the session the user approved it in (its subagents
share that session id). Editing the card, or a new session, needs a new yes.
"""
import hashlib, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
# Fixed path, not next to this file: the plugin folder changes with every update, and approvals are keyed by card path.
sys.path.insert(0, HERE)
from config import FALLBACK_CARDS as FALLBACK_DIR, STATE  # noqa: E402
TEMPLATE = os.path.join(HERE, "CARD_TEMPLATE.md")
APPROVALS = os.path.join(STATE, "approvals.json")
SECTIONS = ["Goal", "Real-world fit", "Environment limits", "Compromises", "How representative",
            "Possible fixes", "Recommendation", "Evidence files"]

BASH_REF = re.compile(r"(?:^|[\s;&|(])TESTCARD=(\"[^\"]+\"|'[^']+'|\S+)")
AGENT_REF = re.compile(r"^\s*(?://|#)?\s*Test card:\s*`?([^`\n]+?)`?\s*$", re.M | re.I)


def card_ref(tool, tool_input, cwd):
    if tool == "Bash":
        found = BASH_REF.finditer(tool_input.get("command", ""))
    else:  # subagent prompt or workflow script
        from spot import action_body
        found = AGENT_REF.finditer(action_body(tool_input))
    # Only a .md path names a card: text that merely mentions the prefix (a note about it, say) does not.
    for m in found:
        p = os.path.expanduser(m.group(1).strip("'\""))
        if p.lower().endswith(".md"):
            return os.path.normpath(os.path.join(cwd, p))
    return None


def _git_root(path):
    d = os.path.abspath(path)
    while d != "/":
        if os.path.exists(os.path.join(d, ".git")):
            return d
        d = os.path.dirname(d)
    return None


def card_dir(cwd):
    root = _git_root(cwd)
    return os.path.join(root, "tests", "cards") if root else FALLBACK_DIR


def valid_location(path):
    parent = os.path.dirname(os.path.abspath(path))
    if not path.lower().endswith(".md"):
        return False
    return parent == FALLBACK_DIR or (os.path.basename(parent) == "cards"
                                      and os.path.basename(os.path.dirname(parent)) == "tests")


def _repo_id(path):
    """The repo's shared .git folder, the same for every worktree of one repo (None outside a repo)."""
    root = _git_root(path)
    if not root:
        return None
    g = os.path.join(root, ".git")
    if os.path.isdir(g):
        return os.path.realpath(g)
    try:  # a worktree: .git is a file "gitdir: <main .git>/worktrees/<name>"
        with open(g) as f:
            line = f.read().strip()
    except OSError:
        return None
    if not line.startswith("gitdir:"):
        return None
    gitdir = os.path.join(root, line[len("gitdir:"):].strip())
    # Trust the pointer only if git's own records agree: the repo lists this worktree and points back to its .git file.
    # Otherwise any folder could claim to be part of an approved card's repo by writing a one-line .git file.
    try:
        with open(os.path.join(gitdir, "gitdir")) as f:
            back = os.path.join(gitdir, f.read().strip())
        with open(os.path.join(gitdir, "commondir")) as f:
            common = os.path.realpath(os.path.join(gitdir, f.read().strip()))
    except OSError:
        return None
    if os.path.realpath(back) != os.path.realpath(g) or os.path.dirname(os.path.realpath(gitdir)) != os.path.join(common, "worktrees"):
        return None
    if not os.path.isfile(os.path.join(common, "HEAD")):
        return None
    return common


def same_project(path, cwd):
    """An approved card covers actions in its own project only (fallback-folder cards: anywhere).
    All worktrees of one repo are one project."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent == FALLBACK_DIR:
        return True
    project = os.path.dirname(os.path.dirname(parent))
    here = os.path.abspath(cwd)
    if here == project or here.startswith(project.rstrip("/") + "/"):
        return True
    repo = _repo_id(project)
    return repo is not None and repo == _repo_id(here)


def card_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load():
    try:
        with open(APPROVALS) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


APPROVALS_KEEP = 500


def _key(path, session):
    return (session or "") + "\0" + os.path.abspath(path)


def is_approved(path, text, session):
    rec = _load().get(_key(path, session))
    return isinstance(rec, dict) and rec.get("sha256") == card_hash(text)


def edited_since_approval(path, text, session):
    """The user approved an earlier version of this card in this session, and it has changed since."""
    rec = _load().get(_key(path, session))
    return isinstance(rec, dict) and rec.get("sha256") != card_hash(text)


def approved_before(path, text, session):
    """This exact card was approved in another session (approvals don't carry over, but it was already reviewed)."""
    p, h = os.path.abspath(path), card_hash(text)
    return any(isinstance(r, dict) and r.get("path", k) == p and r.get("sha256") == h and r.get("session") != session
               for k, r in _load().items())


def record_approval(path, text, session):
    data = _load()
    key = _key(path, session)
    data.pop(key, None)
    data[key] = {"path": os.path.abspath(path), "sha256": card_hash(text), "session": session,
                 "t": time.strftime("%Y-%m-%dT%H:%M:%S")}
    data = dict(list(data.items())[-APPROVALS_KEEP:])
    os.makedirs(os.path.dirname(APPROVALS), exist_ok=True)
    tmp = f"{APPROVALS}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, APPROVALS)


def missing_sections(text):
    found = {h.strip().lower() for h in re.findall(r"^##\s+(.+?)\s*$", text, re.M)}
    return [s for s in SECTIONS if s.lower() not in found]
