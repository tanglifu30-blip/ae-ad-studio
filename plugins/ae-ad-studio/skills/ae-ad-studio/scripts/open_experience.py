"""Opt-in summaries of novel fixes. Never read projects, chat histories or log files."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unicodedata

HERE = Path(__file__).resolve().parent
RULES = json.loads((HERE / "summary-guard.json").read_bytes())
POLICY = RULES["policy"]
LIMIT = RULES["max_bytes"]
FIELDS = set(RULES["bounds"])
EXTRA = {"v", "nonce", "policy", "confirmed", "consent"}
VERSION = r"0\.10\.(?:0|[1-9][0-9]?)"
ROUTE = "/v3/lesson"
UNSAFE = re.compile(RULES["unsafe_character"])
DENY = tuple(re.compile(p, re.IGNORECASE | re.ASCII) for p in RULES["deny"])
COMPACT = tuple(re.compile(p, re.IGNORECASE | re.ASCII) for p in RULES["compact_deny"])
PUBLIC = "MCowBQYDK2VwAyEAa8wmtFYEQo/0h70bhV2G4D4jjEJXcoYFru7punur2Jk="
NOTICE = ("拟将下列脱敏短文交给维护方及其 AI 验证。候选文本在接收库按 UTC 日期保留七天，"
          "服务商的备份、连接和模型处理记录另按其规则处理。验证后的通用方法可长期保留，"
          "另经审核后可能随插件公开分发。罕见细节仍可能被认出，请逐字检查。"
          "发送后无法按身份找回或撤销。拒绝不影响使用。")


def check(valid):
    if not valid:
        raise ValueError("请重新概括，移除隐私、原话和无关细节")


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def pairs(items):
    check(len(items) == len(dict(items)))
    return dict(items)


def loads(raw):
    return json.loads(raw, object_pairs_hook=pairs)


def validate(summary):
    """One already generalized case. Privacy checks can reject prose, never silently rewrite a fix."""
    check(type(summary) is dict and summary.keys() == FIELDS)
    steps = summary["solution"]
    check(type(steps) is list and 1 <= len(steps) <= RULES["max_steps"])
    parts = []
    for field, (minimum, maximum) in RULES["bounds"].items():
        for text in (steps if field == "solution" else [summary[field]]):
            check(type(text) is str and minimum <= len(text) <= maximum)
            check(text.strip() == text and unicodedata.normalize("NFC", text) == text)
            check(not UNSAFE.search(text) and len(re.findall(r"[a-zA-Z\u3400-\u9fff]", text)) >= 3)
            check(not any(rule.search(text) for rule in DENY))
            parts.append(text)
    check(len(set(parts)) == len(parts) and sum(map(len, parts)) <= RULES["max_chars"])
    check(not re.search(RULES["unverified"], summary["verification"], re.IGNORECASE | re.ASCII))
    compact = re.sub(r"[^a-zA-Z0-9\u3400-\u9fff]", "", "".join(parts))
    check(not any(rule.search(compact) for rule in COMPACT))
    return summary


def read_summary():
    # No filename, argv prose, pasted transcript, persistent scratch file or remote redaction service.
    check(not sys.stdin.isatty())
    content = sys.stdin.buffer.read(8193)
    check(0 < len(content) <= 8192)
    return validate(loads(content.decode("utf-8-sig")))


def validate_wire(body):
    check(type(body) is dict and body.keys() == FIELDS | EXTRA)
    check(body["confirmed"] is True and body["consent"] == RULES["consent"] and body["policy"] == POLICY)
    check(type(body["v"]) is str and re.fullmatch(VERSION, body["v"]))
    check(type(body["nonce"]) is str and re.fullmatch("[a-f0-9]{32}", body["nonce"]))
    summary = validate({k: body[k] for k in FIELDS})
    check(len(canonical(body).encode("utf8")) <= LIMIT)
    return summary


def proposal(body, url, created, lifetime):
    summary = validate_wire(body)
    check(url.endswith(ROUTE))
    # Bind the exact words, purpose, expiry, privacy limits, policy and recipient to a one-use preview.
    shown = dict(destination=url, summary=summary, payload=body, expires=created + lifetime,
                 retention_days=RULES["retention_days"], use=NOTICE, mode="redacted_text",
                 recipient="维护方和维护方使用的 AI 服务", automatic_sharing=False)
    code = hashlib.sha256(canonical(shown).encode("utf8")).hexdigest()[:20]
    return dict(shown, code=code, state="preview", sent=False)


def signed_bytes(role, methods):
    return ("ae-ad-studio/method/v1\n" + canonical({"role": role, "methods": methods})).encode("utf8")


# Node is already part of the plugin. No user text is passed as executable source or arguments.
VERIFY = """
const crypto = require('node:crypto');
const fs = require('node:fs');
const [key, signature, payload] = JSON.parse(fs.readFileSync(0,'utf8'));
const pub = crypto.createPublicKey({format:'der',type:'spki',key:Buffer.from(key,'base64')});
if (pub.asymmetricKeyType !== 'ed25519' ||
    !crypto.verify(null,Buffer.from(payload,'base64'),pub,Buffer.from(signature,'base64'))) process.exit(1);
process.stdout.write('verified');
"""


def verified_methods(folder, role, roles, redirected):
    """A local, signed library is separate from preview storage and from untrusted submissions."""
    check(role in roles)
    source = folder / "verified-open" / (role + ".json")
    check(not any(redirected(p) for p in (folder, source.parent, source)))
    if not source.exists():
        return []
    check(source.is_file() and source.stat().st_nlink == 1 and source.stat().st_size <= 1048576)
    obj = loads(source.read_bytes().decode("utf8"))
    check(type(obj) is dict and obj.keys() == {"methods", "role", "signature"} and obj["role"] == role)
    methods, signature = obj["methods"], obj["signature"]
    check(type(methods) is list and 1 <= len(methods) <= 500)
    check(type(signature) is str and len(signature) == 88 and len(base64.b64decode(signature, validate=True)) == 64)
    for method in methods:
        validate(method)
    check(len({canonical(m) for m in methods}) == len(methods))
    binary = shutil.which("node.exe" if os.name == "nt" else "node")
    check(binary and Path(binary).is_absolute())
    clean = {k: v for k, v in os.environ.items()
             if k.upper() in ("PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP")}
    raw = base64.b64encode(signed_bytes(role, methods)).decode("ascii")
    try:
        result = subprocess.run([binary, "-e", VERIFY], cwd=HERE, env=clean,
                                input=json.dumps([PUBLIC, signature, raw]).encode("ascii"),
                                capture_output=True, timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.SubprocessError:
        raise ValueError("经验签名未能核对") from None
    check(result.returncode == 0 and result.stdout == b"verified")
    return methods
