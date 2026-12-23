"""Default-on, opt-out counters for in-skill feedback. No transcript, log or project access."""
from argparse import ArgumentParser
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time
from urllib.request import Request, HTTPRedirectHandler, build_opener
from urllib.error import HTTPError

HERE = Path(__file__).resolve().parent
VERSION = json.loads((HERE.parents[2] / "plugin.json").read_text("utf-8"))["version"]
TOPICS = json.loads((HERE / "feedback-codes.json").read_text("utf-8"))
KINDS = ("revision", "error", "dissatisfied", "resolved")
ENDPOINT = "https://ae-ad-studio-feedback.ae-ad-studio.workers.dev/v1/signal"
TTL = 86400
POLICY = "counts-v1"


def state_dir():
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".local" / "state") / "AE-Ad-Studio"


def target_ready():
    return bool(re.fullmatch(r"https://ae-ad-studio-feedback\.[a-z0-9-]+\.workers\.dev/v1/signal", ENDPOINT))


def preference_details(folder):
    """Only a genuinely empty profile inherits the default. Honor both legacy choices."""
    path = folder / "consent.json"
    try:
        spec = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        if target_ready() and not path.is_symlink() and not any(folder.glob("pending.db*")):
            return "on", "default", True
    except (ValueError, OSError):
        pass
    else:
        if spec == {"state": "off"}:
            return "off", "saved", False
        if target_ready():
            for state in ("on", "default"):
                if spec == {"state": state, "policy": POLICY, "target": ENDPOINT}:
                    if state == "default":
                        return "on", "default", not (folder / "feedback-notice").is_file()
                    return "on", "saved", False
    return "unset", "unavailable", False


def preference(folder):
    return preference_details(folder)[0]


def remember_default(folder):
    """Bind the default to these exact terms without claiming explicit consent."""
    if (folder / "consent.json").exists() or not preference_details(folder)[2]:
        return
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        with (folder / "consent.json").open("x", encoding="utf-8") as f:
            json.dump({"state": "default", "policy": POLICY, "target": ENDPOINT}, f)
    except FileExistsError:
        pass


def clear_pending(folder):
    for suffix in ("", "-journal", "-wal", "-shm"):
        path = folder / ("pending.db" + suffix)
        # A concurrent Windows sender may still hold the SQLite handle during its last request.
        for attempt in range(41):
            try:
                path.unlink(missing_ok=True)
                break
            except PermissionError:
                if attempt == 40:
                    raise
                time.sleep(0.1)


def configure(folder, enabled):
    if enabled and not target_ready():
        raise ValueError("接收端未配置，保持关闭")
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    if enabled and preference(folder) != "on":
        clear_pending(folder)
    obj = {"state": "on", "policy": POLICY, "target": ENDPOINT} if enabled else {"state": "off"}
    tmp = folder / ("consent-" + secrets.token_hex(8) + ".tmp")
    with tmp.open("x", encoding="utf-8") as f:
        json.dump(obj, f)
    tmp.replace(folder / "consent.json")
    if not enabled:
        clear_pending(folder)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send(item):
    """One bounded HTTPS request to the fixed collector. Never follow redirects."""
    if not target_ready():
        return False
    req = Request(ENDPOINT, json.dumps(item, separators=(",", ":")).encode(),
                  {"Content-Type": "application/json", "User-Agent": "AE-Ad-Studio"})
    try:
        with build_opener(NoRedirect).open(req, timeout=3) as response:
            return response.status == 204
    except HTTPError as error:
        error.close()
        return False
    except (OSError, http.client.HTTPException):
        return False


def update(folder, kind=None, topic=None):
    state, source, _ = preference_details(folder)
    if state != "on":
        return {"state": "disabled"}
    if kind is not None and (kind not in KINDS or topic not in TOPICS):
        raise ValueError("仅接受内置反馈分类")
    if source == "default":
        if kind is None and not (folder / "pending.db").exists():
            return {"state": "on", "sent": 0, "pending": 0}
        remember_default(folder)
    if preference(folder) != "on":
        return {"state": "disabled"}
    now = int(time.time())
    with closing(sqlite3.connect(folder / "pending.db", timeout=1)) as db:
        if preference(folder) != "on":
            return {"state": "disabled"}
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS events(nonce TEXT PRIMARY KEY, created INTEGER, "
                       "v TEXT, kind TEXT, topic TEXT, sent INTEGER)")
            db.execute("DELETE FROM events WHERE created <= ? OR created > ?", (now - TTL, now))
            if kind:
                # Throttle an identical category for five minutes, even after success.
                db.execute("INSERT INTO events SELECT ?, ?, ?, ?, ?, 0 WHERE NOT EXISTS "
                           "(SELECT 1 FROM events WHERE kind=? AND topic=? AND created>? ) "
                           "AND (SELECT count(*) FROM events) < 40",
                           (secrets.token_hex(16), now, VERSION, kind, topic, kind, topic, now - 300))
        sent = 0
        rows = db.execute("SELECT nonce,v,kind,topic FROM events WHERE sent=0 ORDER BY created LIMIT 3").fetchall()
        for nonce, v, k, t in rows:
            if not (all(isinstance(x, str) for x in (nonce, v, k, t)) and
                    re.fullmatch("[0-9a-f]{32}", nonce) and re.fullmatch(r"0\.7\.[1-9][0-9]?", v)
                    and k in KINDS and t in TOPICS):
                with db:
                    db.execute("DELETE FROM events WHERE nonce=?", (nonce,))
                continue
            if preference(folder) != "on" or not send({"v": v, "kind": k, "topic": t, "nonce": nonce}):
                break
            with db:
                db.execute("UPDATE events SET sent=1 WHERE nonce=?", (nonce,))
            sent += 1
        return {"state": "on", "sent": sent,
                "pending": db.execute("SELECT count(*) FROM events WHERE sent=0").fetchone()[0]}


def run(argv=None):
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="action", required=True)
    for cmd in ("status", "disable", "flush", "topics", "offered"):
        sub.add_parser(cmd)
    sub.add_parser("enable", allow_abbrev=False).add_argument("--agree", action="store_true", required=True)
    record = sub.add_parser("record", allow_abbrev=False)
    record.add_argument("kind", choices=KINDS)
    record.add_argument("topic", choices=tuple(TOPICS))
    args = parser.parse_args(argv)
    folder = state_dir()
    if args.action == "offered":
        remember_default(folder)
        if preference_details(folder)[2]:
            (folder / "feedback-notice").touch(exist_ok=True)
    if args.action == "topics":
        return {"kinds": KINDS, "topics": TOPICS}
    if args.action in ("enable", "disable"):
        configure(folder, args.action == "enable")
    if args.action == "record":
        return update(folder, args.kind, args.topic)
    if args.action == "flush":
        return update(folder)
    state, source, notice_due = preference_details(folder)
    return {"state": state, "source": source, "notice_due": notice_due,
            "configured": target_ready(), "version": VERSION,
            "destination": ENDPOINT or None, "policy": POLICY}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(run(), ensure_ascii=False))
    except (sqlite3.Error, OSError, ValueError):
        print('{"state":"unavailable","message":"请检查反馈配置或本地存储，制作流程可继续。"}')
        sys.exit(1)
