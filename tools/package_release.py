"""Create a deterministic Codex local marketplace containing the runtime only."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "plugins/ae-ad-studio"
CATALOG = ROOT / ".agents/plugins/marketplace.json"
ASSETS = {"plugin.json", "mcp.json", ".mcp.json", ".codex-plugin/plugin.json",
          "assets/keyframe.png", "creative/server/cli.mjs", "creative/server/dist/studio.js",
          "creative/server/package.json", "creative/server/THIRD_PARTY_NOTICES.txt",
          "creative/knowledge/dist/patterns.bundle.json"}
SKILL = "skills/ae-ad-studio/"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def files():
    items = {CATALOG.relative_to(ROOT).as_posix(): CATALOG.read_bytes()}
    for file in RUNTIME.rglob("*"):
        check(not file.is_symlink() and file.resolve().is_relative_to(RUNTIME), "Unexpected link")
        if not file.is_file() or "__pycache__" in file.parts:
            continue
        rel = file.relative_to(RUNTIME).as_posix()
        allowed = rel in ASSETS or (rel.startswith(SKILL) and file.suffix in
                  {".md", ".yaml", ".py", ".jsx", ".json", ".html"})
        check(allowed and not any(s.startswith(".") for s in file.parts[len(RUNTIME.parts):]
                                  if s not in {".mcp.json", ".codex-plugin"}), "Unexpected file " + rel)
        b = file.read_bytes()
        if file.suffix != ".png":
            b = b.replace(b"\r\n", b"\n")
            check(not re.search(rb"-----BEGIN [A-Z ]*PRIVATE KEY|gh[pousr]_[A-Za-z0-9]{30}|"
                                rb"sk-[A-Za-z0-9_-]{30}|[a-zA-Z]:[\\/]+Users[\\/]+", b), "Review " + rel)
        items[file.relative_to(ROOT).as_posix()] = b
    for name in ASSETS | {SKILL+"SKILL.md", SKILL+"scripts/feedback.py", SKILL+"scripts/feedback-codes.json"}:
        check("plugins/ae-ad-studio/"+name in items, "Missing " + name)
    return items


def main():
    manifest = json.loads((RUNTIME / "plugin.json").read_bytes())
    version = manifest["version"]
    check(re.fullmatch(r"\d+\.\d+\.\d+", version), "Version expected")
    data = files()
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    target = build / f"ae-ad-studio-{version}.zip"
    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        tmp = scratch / target.name
        with zipfile.ZipFile(tmp, "w") as archive:
            for path, content in sorted(data.items()):
                entry = zipfile.ZipInfo(path, date_time=(2026, 1, 1, 0, 0, 0))
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=8)
        with zipfile.ZipFile(tmp) as archive:
            check(not archive.testzip() and sorted(data) == archive.namelist(), "Invalid ZIP")
            archive.extractall(scratch)
        unpacked = scratch / "plugins/ae-ad-studio"
        info = json.loads(subprocess.check_output(
            ["node", unpacked / "creative/server/cli.mjs", "doctor"], cwd=scratch, timeout=40))
        check(info["service"]["version"] == version and len(info["tools"]) == 4, "Bad runtime")
        payload = tmp.read_bytes()
        check(not target.exists() or target.read_bytes() == payload, "Existing artifact differs. Use a new version.")
        target.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    target.with_suffix(".sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii", newline="\n")
    print(target.name, len(data), len(payload), digest)


if __name__ == "__main__":
    main()
