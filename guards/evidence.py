"""Real evidence for the judge (user's option B): the action, the scripts/config it runs, and the card's evidence files.

Everything is redacted before it leaves the machine; secret-looking files are never read.
"""
import os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shared import cd_dirs  # noqa: E402

MAX_CHARS = 20000
PER_FILE = 8000
EXTS = (".py", ".sh", ".js", ".mjs", ".ts", ".toml", ".json", ".yaml", ".yml", ".cfg", ".ini")
SECRET_NAME = re.compile(r"(^\.env)|key|secret|token|credential|password", re.I)
REDACTIONS = [
    # bounded \w{0,40} with a word boundary: unbounded \w* backtracks quadratically on long tokens (70 s on 60K chars)
    (re.compile(r"(\b\w{0,40}(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)\w{0,40}[\"']?\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|\S+)", re.I), r"\1[REDACTED]"),
    (re.compile(r"(--?[\w-]{0,40}(?:key|token|secret|password)[\w-]{0,40}[ =])(\S+)", re.I), r"\1[REDACTED]"),
    (re.compile(r"(://[^:/\s@]{1,64}:)[^@\s/]{1,256}(@)"), r"\1[REDACTED]\2"),
    (re.compile(r"(Bearer\s+)\S+", re.I), r"\1[REDACTED]"),
    (re.compile(r"sk-[A-Za-z0-9_-]{8,}"), "[REDACTED]"),
]


def redact(text):
    for rx, rep in REDACTIONS:
        text = rx.sub(rep, text)
    return text


def _named_files(command, dirs):
    out = []
    for tok in re.split(r"[\s'\"=();|&<>]+", command):
        if not tok.lower().endswith(EXTS) and not os.path.basename(tok).startswith(".env"):
            continue
        for d in dirs:
            p = os.path.normpath(os.path.join(d, os.path.expanduser(tok)))
            if os.path.isfile(p):
                out.append(p)
                break
    return out


def _card_files(card_text):
    m = re.search(r"^##\s*Evidence files\s*$(.*?)(?=^##\s|\Z)", card_text or "", re.M | re.S)
    if not m:
        return []
    paths = []
    for line in m.group(1).splitlines():
        p = os.path.expanduser(line.strip().lstrip("-*").strip().strip("`"))
        if p and os.path.isfile(p):
            paths.append(p)
    return paths


def _read(p):
    if SECRET_NAME.search(os.path.basename(p)):
        return None
    try:
        return open(p, encoding="utf-8", errors="ignore").read(PER_FILE)
    except OSError:
        return None


def collect(tool, tool_input, cwd, card_text):
    from spot import action_body
    action = action_body(tool_input)
    parts = [f"=== ACTION ({tool}) ===\n{action[:6000]}"]
    dirs = list(dict.fromkeys([cwd] + cd_dirs(action, cwd))) if tool == "Bash" else [cwd]
    files = (_named_files(action, dirs) if tool == "Bash" else []) + _card_files(card_text)
    for p in dict.fromkeys(files):
        body = _read(p)
        if body is not None:
            parts.append(f"=== FILE {p} ===\n{body}")
    return redact("\n\n".join(parts))[:MAX_CHARS]
