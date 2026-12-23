"""Check one built ZIP or this repository's Git marketplace in a disposable Codex home."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = "ae-ad-studio"
MARKET = "ae-ad-studio-community"
REMOTE = "tanglifu30-blip/ae-ad-studio"


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def cli_path():
    sdk = Path(os.environ.get("APPDATA", ".")) / "npm/node_modules/@openai/codex/node_modules/@openai"
    exe = next(sdk.glob("codex-win32-*/vendor/*/bin/codex.exe"), None) or shutil.which("codex.exe")
    check(exe, "Install the Codex CLI for Windows first")
    return exe


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    flags = argparse.ArgumentParser()
    flags.add_argument("--github", action="store_true")
    opts = flags.parse_args()
    version = json.loads((ROOT / "plugins" / PLUGIN / "plugin.json").read_bytes())["version"]
    bundle = ROOT / "build" / f"{PLUGIN}-{version}.zip"
    check(digest(bundle) == bundle.with_suffix(".sha256").read_text("ascii").split()[0], "ZIP checksum failed")
    with tempfile.TemporaryDirectory(prefix="studio-test-") as work:
        work = Path(work).resolve()
        home = work / "home"
        home.mkdir()
        env = {k:v for k,v in os.environ.items() if not any(key in k.upper() for key in
               ("CODEX", "SECRET", "KEY", "PASSWORD", "TOKEN", "AUTH_", "OPENAI", "NODE_OPTIONS", "NODE_PATH", "PYTHONPATH"))}
        env.update(CODEX_HOME=str(home), CODEX_DISABLE_UPDATE_CHECK="1", GIT_TERMINAL_PROMPT="0",
                   GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="credential.helper", GIT_CONFIG_VALUE_0="")
        def command(*args):
            p = subprocess.run(args, env=env, cwd=work, timeout=120, capture_output=True)
            if p.returncode:
                raise RuntimeError("Isolated verification failed for " + Path(args[0]).name +
                                   " (exit " + str(p.returncode) + ") " + p.stderr.decode("utf-8","replace")[-280:])
            return json.loads(p.stdout)
        with zipfile.ZipFile(bundle) as z:
            check(z.testzip() is None, "Corrupt member")
            expected = {}
            for member in z.namelist():
                check(member.startswith(("plugins/ae-ad-studio/", ".agents/plugins/"))
                      and work in (work / "source" / member).resolve().parents
                      and ".." not in member and "\\" not in member, "Unexpected archive member")
                if member.startswith("plugins/"):
                    expected[member.split("/", 2)[2]] = hashlib.sha256(z.read(member)).hexdigest()
            z.extractall(work / "source")
        cli = cli_path()
        source = REMOTE if opts.github else str(work / "source")
        info = command(cli, "plugin", "marketplace", "add", source, "--json")
        check(info["marketplaceName"] == MARKET, "Unexpected marketplace")
        command(cli, "plugin", "add", PLUGIN + "@" + MARKET, "--json")
        installed = home / "plugins/cache" / MARKET / PLUGIN / version
        actual = {p.relative_to(installed).as_posix():digest(p) for p in installed.rglob("*") if p.is_file()}
        normalize = lambda b: hashlib.sha256(b.replace(b"\r\n", b"\n")).hexdigest()
        if opts.github:
            for p in installed.rglob("*"):
                if p.is_file() and p.suffix != ".png":
                    actual[p.relative_to(installed).as_posix()] = normalize(p.read_bytes())
        check(actual == expected, "Installed plugin differs from verified release ZIP")
        scripts = installed / "skills" / PLUGIN / "scripts"
        info = command(sys.executable, "-B", "-X", "utf8", scripts / "ae_studio.py", "creative", "doctor")
        check(info["ok"] and info["data"]["ready"] and len(info["data"]["tools"]) == 4, "Doctor failed")
        catalog = command("node", installed / "creative/server/cli.mjs", "patterns")
        check(len(catalog["patterns"]) == 6, "Pattern search failed")
        print(json.dumps(dict(source="github" if opts.github else "zip", version=version,
                              installed_files=len(actual), ready=True, tools=4, patterns=len(catalog["patterns"]))))


if __name__ == "__main__":
    main()
