"""Opt-in diagnostics, coded or redacted one-use experiences and verified role advice."""
from contextlib import contextmanager
from pathlib import Path
from importlib.util import module_from_spec, spec_from_file_location
from urllib.request import Request, build_opener
from urllib.error import HTTPError
import hashlib
import http.client
import json
import os
import re
import secrets
import sqlite3
import time

HERE = Path(__file__).resolve().parent
_spec = spec_from_file_location("open_experience", HERE / "open_experience.py")
novel = module_from_spec(_spec)
_spec.loader.exec_module(novel)
LIB = json.loads((HERE / "case-catalog.json").read_bytes())
ISSUES = LIB["issues"]
ROLES = tuple(sorted({row["role"] for row in ISSUES.values()}))
POLICY = "diagnostics-v1"
SHARE = "lesson-v1"
LIFETIME = 3600
VERSION = r"0\.(?:9|10|11)\.(?:0|[1-9][0-9]?)"
CASE_FIELDS = {"issue", "context", "steps", "proof"}
FIELDS = CASE_FIELDS | {"v", "nonce", "policy", "confirmed", "consent"}
DIAG_FIELDS = {"v", "nonce", "policy", "kind", "issue", "context", "impact"}
ACTIONS = ("catalog", "lessons", "enable-diagnostics", "disable-diagnostics", "diagnose",
           "allow-previews", "stop-previews", "preview", "preview-open", "preview-creative",
           "show", "discard", "share", "share-open", "share-creative")


def need(valid):
    if not valid:
        raise ValueError("不符合反馈范围或凭据已失效")


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()


def resolve(issue, context):
    need(type(issue) is str and issue in ISSUES)
    item = ISSUES[issue]
    need(type(context) is str and context in item["contexts"])
    return item


def validate_case(case, role=None):
    """Rebuild all displayed prose from this installation's read-only catalog."""
    need(type(case) is dict and case.keys() == CASE_FIELDS)
    item = resolve(case["issue"], case["context"])
    need(role is None or item["role"] == role)
    steps = case["steps"]
    need(type(steps) is list and 1 <= len(steps) <= 4)
    need(all(type(s) is str and s in item["steps"] for s in steps) and len(set(steps)) == len(steps))
    need(type(case["proof"]) is str and case["proof"] in item["proofs"])
    return dict(role=item["role"], topic=item["topic"], context=LIB["contexts"][case["context"]],
                problem=item["problem"], solution=[LIB["steps"][x] for x in steps],
                check=LIB["proofs"][case["proof"]])


def valid_wire(body, lesson):
    need(type(body) is dict and body.keys() == (FIELDS if lesson else DIAG_FIELDS))
    for k, v in body.items():
        if k not in ("steps", "confirmed"):
            need(type(v) is str)
    need(re.fullmatch(VERSION, body["v"]) and re.fullmatch("[0-9a-f]{32}", body["nonce"]))
    if lesson:
        need(body["policy"] == SHARE and body["confirmed"] is True and body["consent"] == "once")
        return validate_case({k: body[k] for k in CASE_FIELDS})
    need(body["policy"] == POLICY and body["kind"] in ("revision", "error", "dissatisfied", "resolved"))
    need(body["impact"] in LIB["impacts"])
    return resolve(body["issue"], body["context"])


def catalog(topic=None):
    issues = {k: v for k, v in ISSUES.items() if not topic or v["topic"] == topic}
    return dict(issues=issues, impacts=LIB["impacts"],
                **{field: {k: LIB[field][k] for k in sorted({s for i in issues.values() for s in i[field]})}
                   for field in ("contexts", "proofs", "steps")})


def redirected(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def lessons(folder, role, topic=None, offset=0):
    need(role in ROLES and type(offset) is int and 0 <= offset <= 2000)
    # Coded cases and signed, locally verified descriptions are read from separate stores.
    builtin = HERE.parents[1] / role / "references/verified-cases.json"
    local = folder / "verified" / (role + ".json")
    result, seen = [], set()
    ignored = False
    for file, source in ((builtin, "bundle"), (local, "verified-local")):
        try:
            if source != "bundle" and not file.exists():
                continue
            need(not any(redirected(p) for p in (file, file.parent, file.parent.parent)))
            need(file.is_file() and file.stat().st_size <= 131072)
            entries = json.loads(file.read_bytes())
            need(type(entries) is list and len(entries) <= 500)
            safe = [(digest(case), validate_case(case, role)) for case in entries]
        except (OSError, ValueError, RecursionError):
            if source == "bundle":
                raise
            ignored = True
            continue
        for key, item in reversed(safe):
            if key not in seen and (not topic or item["topic"] == topic):
                result.append(dict(item, source=source))
                seen.add(key)
    extra = []
    # A topic filter applies only to coded cases. Unclassified methods have their own view.
    if not topic:
        try:
            checked = novel.verified_methods(folder, role, ROLES, redirected)
            extra = [dict(role=role, topic=None, source="verified-open", context=m["context"],
                          problem=m["problem"], solution=m["solution"], check=m["verification"])
                     for m in reversed(checked)]
        except (ValueError, OSError, RecursionError):
            ignored = True
    writing = []
    if role == novel.CREATIVE_ROLE and not topic:
        try:
            checked = novel.verified_methods(folder, role, ROLES, redirected, creative=True)
            writing = [dict(role=role, topic=None, source="verified-creative", context=m["context"],
                            problem=m["problem"], solution=m["solution"], boundary=m["boundary"],
                            check=m["verification"], evidence="synthetic_blind_comparison")
                       for m in reversed(checked)]
        except (ValueError, OSError, RecursionError):
            ignored = True
    # Keep each path visible and the whole library reachable.
    results = result[:6] + writing[:8] + extra[:6] + writing[8:] + result[6:] + extra[6:]
    return dict(role=role, total=len(results), entries=results[offset:offset + 20],
                next_offset=offset + 20 if offset + 20 < len(results) else None,
                ignored_invalid_local=ignored)


@contextmanager
def locked(folder):
    """Keep preference changes, consuming one draft and deduplication serialized."""
    path = folder / "learning.db"
    need(not redirected(folder) and not redirected(path))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    need(not path.exists() or (path.is_file() and path.stat().st_nlink == 1))
    db = sqlite3.connect(path, timeout=6, isolation_level=None)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS choices (id INTEGER PRIMARY KEY CHECK(id=1), "
                   "target TEXT, policy TEXT, diagnostics INTEGER, previews INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS preview (id INTEGER PRIMARY KEY CHECK(id=1), created INTEGER, "
                   "code TEXT, body TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS recent (fingerprint TEXT PRIMARY KEY, ts INTEGER)")
        now = int(time.time())
        db.execute("DELETE FROM preview WHERE created <= ? OR created > ?", (now - LIFETIME, now))
        db.execute("DELETE FROM recent WHERE ts <= ? OR ts > ?", (now - 300, now))
        yield db, now
        db.commit()
    finally:
        db.close()


def choice(db, base, legacy_off):
    row = db.execute("SELECT target,policy,diagnostics,previews FROM choices WHERE id=1").fetchone()
    if row is None:
        return False, not legacy_off
    if (not base or row[:2] != (base, POLICY + "/" + SHARE) or
            row[2] not in (0, 1) or row[3] not in (0, 1)):
        return False, False
    return bool(row[2]), bool(row[3])


def set_choice(db, base, diagnostic, previews):
    db.execute("INSERT OR REPLACE INTO choices VALUES(1,?,?,?,?)",
               (base, POLICY + "/" + SHARE, int(diagnostic), int(previews)))
    if not previews:
        db.execute("DELETE FROM preview")
    if not diagnostic:
        db.execute("DELETE FROM recent")


def inspect(folder, base, legacy_off):
    diagnostics, previews, pending = False, not legacy_off, False
    try:
        if (folder / "learning.db").exists():
            with locked(folder) as (db, _):
                diagnostics, previews = choice(db, base, legacy_off)
                pending = previews and db.execute("SELECT count(*) FROM preview").fetchone()[0] == 1
    except (ValueError, OSError, sqlite3.Error):
        return dict(diagnostics="off", experiences="off", pending=False, storage="unavailable")
    return dict(diagnostics="on" if base and diagnostics else "off",
                experiences="ask_each_time" if base and previews else "off", pending=bool(base and pending))


def stop(folder, base):
    with locked(folder) as (db, _):
        set_choice(db, base, False, False)


def preview(body, url, created):
    summary = valid_wire(body, True)
    shown = dict(destination=url, summary=summary, payload=body, expires=created + LIFETIME,
                 retention_days=30, use="仅用于验证和改进角色技能。经复核的通用方法可能随插件分发。")
    return dict(shown, code=digest(shown)[:20], state="preview", sent=False)


def post(url, body, redirect_handler):
    if url.endswith((novel.ROUTE, novel.REVISION_ROUTE)):
        novel.validate_wire(body, creative=url.endswith(novel.REVISION_ROUTE))
        data = canonical(body).encode("utf8")
    else:
        need(url.endswith(("/v2/lesson", "/v2/diagnostic")))
        valid_wire(body, url.endswith("/v2/lesson"))
        data = canonical(body).encode("ascii")
        need(len(data) <= 512)
    req = Request(url, data, {"Content-Type": "application/json", "User-Agent": "AE-Ad-Studio"})
    try:
        with build_opener(redirect_handler).open(req, timeout=3) as response:
            return response.status == 204 and response.geturl() == url
    except HTTPError as error:
        error.close()
    except (OSError, http.client.HTTPException):
        pass
    return False


def options(sub, topics):
    for name in ACTIONS:
        p = sub.add_parser(name, allow_abbrev=False)
        if name in ("catalog", "lessons"):
            if name == "lessons":
                p.add_argument("role", choices=ROLES)
                p.add_argument("--offset", type=int, default=0)
            p.add_argument("--topic", choices=tuple(topics))
        elif name == "diagnose":
            p.add_argument("kind", choices=("revision", "error", "dissatisfied", "resolved"))
            p.add_argument("issue", choices=tuple(ISSUES))
            p.add_argument("context", choices=tuple(LIB["contexts"]))
            p.add_argument("impact", choices=tuple(LIB["impacts"]))
        elif name == "preview":
            p.add_argument("issue", choices=tuple(ISSUES))
            p.add_argument("context", choices=tuple(LIB["contexts"]))
            p.add_argument("--steps", choices=tuple(LIB["steps"]), nargs="+", required=True)
            p.add_argument("--proof", choices=tuple(LIB["proofs"]), required=True)
            p.add_argument("--confirmed", action="store_true", required=True)
        elif name in ("preview-open", "preview-creative"):
            p.add_argument("--confirmed", action="store_true", required=True)
            if name == "preview-creative":
                p.add_argument("--compared", action="store_true", required=True)
        elif name in ("show", "discard", "share", "share-open", "share-creative"):
            p.add_argument("code")
        if name in ("enable-diagnostics", "allow-previews", "share", "share-open", "share-creative"):
            p.add_argument("--agree", action="store_true", required=True)


def run(args, folder, base, version, legacy_off, redirect_handler):
    cmd = args.action
    if cmd == "catalog":
        return catalog(args.topic)
    if cmd == "lessons":
        return lessons(folder, args.role, args.topic, args.offset)
    if cmd in ("show", "share", "share-open", "share-creative", "discard"):
        need(re.fullmatch("[0-9a-f]{20}", args.code))
    if not base and cmd not in ("stop-previews", "disable-diagnostics", "discard"):
        return {"state": "disabled", "sent": False}
    url = base + "/v2/lesson"
    with locked(folder) as (db, now):
        diag, ask = choice(db, base, legacy_off)
        if cmd in ("enable-diagnostics", "disable-diagnostics", "allow-previews", "stop-previews"):
            if cmd in ("enable-diagnostics", "disable-diagnostics"):
                diag = cmd == "enable-diagnostics"
            else:
                ask = cmd == "allow-previews"
            set_choice(db, base, diag, ask)
            return dict(diagnostics="on" if diag else "off", experiences="ask_each_time" if ask else "off",
                        sent=False)
        if cmd == "diagnose":
            if not diag:
                return {"state": "disabled", "sent": False}
            event = dict(v=version, policy=POLICY, kind=args.kind, issue=args.issue,
                         context=args.context, impact=args.impact)
            key = digest(event)
            body = dict(event, nonce=secrets.token_hex(16))
            valid_wire(body, False)
            if db.execute("SELECT 1 FROM recent WHERE fingerprint=?", (key,)).fetchone():
                return {"state": "duplicate", "sent": False}
            db.execute("INSERT INTO recent VALUES(?,?)", (key, now))
            ok = post(base + "/v2/diagnostic", body, redirect_handler)
            return {"state": "sent" if ok else "unconfirmed", "sent": ok}
        if not ask:
            return {"state": "disabled", "sent": False}
        if cmd in ("preview", "preview-open", "preview-creative"):
            # One slot across all formats. A rejected rewrite cannot revive an earlier approval.
            db.execute("DELETE FROM preview")
            if cmd != "preview":
                try:
                    creative = cmd == "preview-creative"
                    need(not creative or args.compared is True)
                    rules = novel.CREATIVE if creative else novel.RULES
                    route = novel.REVISION_ROUTE if creative else novel.ROUTE
                    draft = novel.read_summary(creative=creative)
                    body = dict(draft, v=version, policy=rules["policy"], confirmed=args.confirmed,
                                consent=rules["consent"], nonce=secrets.token_hex(16))
                    report = novel.proposal(body, base + route, now, LIFETIME, creative=creative)
                except (ValueError, OSError, RecursionError):
                    return dict(state="rewrite", sent=False, pending=False,
                                message="请在当前对话中重新概括，去掉身份、原话、路径、代码和独有细节。仍有风险就放弃。")
            else:
                body = dict(v=version, policy=SHARE, issue=args.issue, context=args.context,
                            steps=args.steps, proof=args.proof, confirmed=args.confirmed,
                            consent="once", nonce=secrets.token_hex(16))
                report = preview(body, url, now)
            # Only the most recently displayed proposal can receive consent.
            db.execute("INSERT OR REPLACE INTO preview VALUES(1,?,?,?)", (now, report["code"], canonical(body)))
            return report

        row = db.execute("SELECT created,code,body FROM preview WHERE id=1").fetchone()
        if not row or not isinstance(row[1], str) or row[1] != args.code:
            return {"state": "no_match", "sent": False}
        if cmd == "discard":
            db.execute("DELETE FROM preview")
            return {"state": "discarded", "sent": False}
        try:
            created, code, raw = row
            need(type(created) is int and type(raw) is str and len(raw) <= novel.LIMIT)
            body = novel.loads(raw)
            need(type(body) is dict)
            is_open = body.get("policy") == novel.POLICY
            creative = body.get("policy") == novel.CREATIVE["policy"]
            if is_open or creative:
                url = base + (novel.REVISION_ROUTE if creative else novel.ROUTE)
                shown = novel.proposal(body, url, created, LIFETIME, creative=creative)
            else:
                need(len(raw) <= 512)
                shown = preview(body, url, created)
            need(shown["code"] == code and body["v"] == version and canonical(body) == raw)
            need(created <= int(time.time()) < shown["expires"])
        except (ValueError, RecursionError):
            db.execute("DELETE FROM preview")
            return {"state": "invalid", "sent": False}
        if cmd == "show":
            return shown
        if cmd != ("share-creative" if creative else "share-open" if is_open else "share"):
            return {"state": "format_mismatch", "sent": False}
        need(args.agree is True)
        # Consume *before* I/O. No replay after timeout, crash or concurrent click.
        db.execute("DELETE FROM preview")
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        if (not choice(db, base, legacy_off)[1] or db.execute("SELECT 1 FROM preview").fetchone()
                or not created <= int(time.time()) < shown["expires"]):
            return {"state": "disabled", "sent": False}
        ok = post(url, body, redirect_handler)
        return {"state": "sent" if ok else "unconfirmed", "sent": ok, "retry": False}
