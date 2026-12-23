"""Compare an index, tree or release with the reviewed public file inventory.

Run this copy from a trusted checkout. Local rules are defense in depth. A
separate trusted check and a human review are needed for changes to policy,
source semantics, licenses and publication rights.
"""
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import NamedTuple
import zipfile


ROOT = Path(__file__).resolve().parents[1]
POLICY_VERSION = 6
PLUGIN = "plugins/ae-ad-studio/"
CATALOG = ".agents/plugins/marketplace.json"
ICON = PLUGIN + "assets/keyframe.png"
ICON_SHA256 = "cb8bbd59ccaaae7124b3a736e388391cf21deca623337006b227da550ce333df"

# Exact paths, never a directory walk. Review changes to either list explicitly.
RUNTIME = frozenset(PLUGIN + path for path in """
.codex-plugin/plugin.json
.mcp.json
assets/keyframe.png
assets/keyframe.svg
skills/ae-ad-studio/references/execution.md
skills/ae-ad-studio/references/verified-cases.json
skills/ae-ad-studio/scripts/case-catalog.json
skills/ae-ad-studio/scripts/experience.py
skills/ae-ad-studio/scripts/open_experience.py
skills/ae-ad-studio/scripts/summary-guard.json
skills/ae-production/references/verified-cases.json
skills/ae-review/references/verified-cases.json
skills/video-creative/references/verified-cases.json
skills/ae-production/SKILL.md
skills/ae-production/agents/openai.yaml
skills/ae-review/SKILL.md
skills/ae-review/agents/openai.yaml
skills/video-creative/SKILL.md
skills/video-creative/agents/openai.yaml
skills/video-creative/references/anti-slop-human-voice.md
skills/video-creative/references/divergence-algorithms.md
skills/video-creative/references/false-hook.md
skills/video-creative/references/learning.md
skills/video-creative/references/revision-comparison.md
skills/video-creative/references/voice-direction.md
skills/video-creative/references/platform-douyin-toutiao.md
skills/video-creative/references/platform-guangdiantong-ads.md
skills/video-creative/references/platform-xiaohongshu.md
skills/video-creative/references/tools.md
skills/video-creative/references/writing.md
creative/knowledge/dist/patterns.bundle.json
creative/server/THIRD_PARTY_NOTICES.txt
creative/server/cli.mjs
creative/server/dist/studio.js
creative/server/package.json
mcp.json
plugin.json
skills/ae-ad-studio/SKILL.md
skills/ae-ad-studio/agents/openai.yaml
skills/ae-ad-studio/references/actors.md
skills/ae-ad-studio/references/combat-example.json
skills/ae-ad-studio/references/combat.md
skills/ae-ad-studio/references/creative.md
skills/ae-ad-studio/references/feedback.md
skills/ae-ad-studio/references/live.md
skills/ae-ad-studio/references/measurements.md
skills/ae-ad-studio/references/production.md
skills/ae-ad-studio/references/quality.md
skills/ae-ad-studio/references/recheck.md
skills/ae-ad-studio/references/timeline.md
skills/ae-ad-studio/references/workflow.md
skills/ae-ad-studio/scripts/actors.py
skills/ae-ad-studio/scripts/auto_visual.py
skills/ae-ad-studio/scripts/native_intake.py
skills/ae-ad-studio/scripts/preflight.py
skills/ae-ad-studio/scripts/templates/native_intake.jsx
skills/ae-ad-studio/scripts/text_guard.py
skills/ae-ad-studio/scripts/updates.py
skills/ae-ad-studio/scripts/adjust.py
skills/ae-ad-studio/scripts/ae_host.py
skills/ae-ad-studio/scripts/ae_studio.py
skills/ae-ad-studio/scripts/analysis.py
skills/ae-ad-studio/scripts/armory.py
skills/ae-ad-studio/scripts/audit.py
skills/ae-ad-studio/scripts/ballistics.py
skills/ae-ad-studio/scripts/casebook.py
skills/ae-ad-studio/scripts/combat.py
skills/ae-ad-studio/scripts/contracts.py
skills/ae-ad-studio/scripts/coordinates.py
skills/ae-ad-studio/scripts/core.py
skills/ae-ad-studio/scripts/creative_bridge.py
skills/ae-ad-studio/scripts/delivery.py
skills/ae-ad-studio/scripts/engagement.py
skills/ae-ad-studio/scripts/feedback-codes.json
skills/ae-ad-studio/scripts/feedback.py
skills/ae-ad-studio/scripts/followup.py
skills/ae-ad-studio/scripts/guarded_cut.py
skills/ae-ad-studio/scripts/integrated_creative.py
skills/ae-ad-studio/scripts/isolate.py
skills/ae-ad-studio/scripts/layer_index.py
skills/ae-ad-studio/scripts/lifecycle.py
skills/ae-ad-studio/scripts/live.py
skills/ae-ad-studio/scripts/live_fire.py
skills/ae-ad-studio/scripts/live_focus.py
skills/ae-ad-studio/scripts/live_formation.py
skills/ae-ad-studio/scripts/live_index.py
skills/ae-ad-studio/scripts/poses.py
skills/ae-ad-studio/scripts/probes.py
skills/ae-ad-studio/scripts/provenance.py
skills/ae-ad-studio/scripts/relocalize.py
skills/ae-ad-studio/scripts/render_guard.py
skills/ae-ad-studio/scripts/rig_copy.py
skills/ae-ad-studio/scripts/rules.py
skills/ae-ad-studio/scripts/sound.py
skills/ae-ad-studio/scripts/voice_direction.py
skills/ae-ad-studio/scripts/templates/actors.jsx
skills/ae-ad-studio/scripts/templates/alpha.jsx
skills/ae-ad-studio/scripts/templates/casebook.html
skills/ae-ad-studio/scripts/templates/engine.jsx
skills/ae-ad-studio/scripts/templates/inspect.jsx
skills/ae-ad-studio/scripts/templates/isolate.jsx
skills/ae-ad-studio/scripts/templates/layers.html
skills/ae-ad-studio/scripts/templates/live.jsx
skills/ae-ad-studio/scripts/templates/live_focus.jsx
skills/ae-ad-studio/scripts/templates/live_formation.jsx
skills/ae-ad-studio/scripts/templates/live_trials.jsx
skills/ae-ad-studio/scripts/templates/review.html
skills/ae-ad-studio/scripts/templates/variant-review.html
skills/ae-ad-studio/scripts/templates/variants.jsx
skills/ae-ad-studio/scripts/templates/witness.jsx
skills/ae-ad-studio/scripts/timeline.py
skills/ae-ad-studio/scripts/tracking.py
skills/ae-ad-studio/scripts/turns.py
skills/ae-ad-studio/scripts/variant_index.py
skills/ae-ad-studio/scripts/variants_compare.py
skills/ae-ad-studio/scripts/vision.py
""".split())
ZIP_MEMBERS = RUNTIME | {CATALOG}

TRACKED = ZIP_MEMBERS | frozenset("""
.gitattributes
.github/ISSUE_TEMPLATE/bug.yml
.github/ISSUE_TEMPLATE/config.yml
.github/ISSUE_TEMPLATE/feature.yml
.github/ISSUE_TEMPLATE/quality.yml
.github/workflows/check.yml
.github/workflows/feedback.yml
.gitignore
CHANGELOG.md
README.md
collector/README.md
collector/schema.sql
collector/worker.mjs
collector/worker.test.mjs
collector/wrangler.jsonc
docs/editions.md
docs/feedback.md
docs/maintenance.md
docs/privacy.md
tests/test_feedback_report.py
tests/test_plugin.py
tests/test_auto_visual.py
tests/test_native_intake.py
tests/test_text_guard.py
tests/test_updates.py
tests/test_public_guard.py
tests/test_signal_client.py
tests/test_signal_report.py
tools/creative/build.mjs
tools/creative/cli.mjs
tools/creative/package-lock.json
tools/creative/package.json
tools/creative/src/compliance.ts
tools/creative/src/openings.ts
tools/creative/src/patterns.ts
tools/creative/src/storyboard.ts
tools/creative/src/studio.ts
tools/endpoint_check.py
tools/feedback_report.py
tools/package_release.py
tools/public_guard.py
tools/signal_report.py
tools/verify_install.py
tools/creative/src/handoff.ts
tools/creative/src/knowledge.ts
tools/creative/src/pattern.schema.json
tools/creative/src/validate.mjs
tools/creative/test-knowledge.mjs
tests/test_distribution.py
tests/test_experience.py
tests/test_open_experience.py
tests/test_creative_experience.py
tests/test_voice_direction.py
""".split())

DIRECTORIES = {p.as_posix() for f in TRACKED for p in Path(f).parents if p != Path(".")}
OID = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})")
MAX_BLOB = 2 * 1024 * 1024
MAX_TOTAL = 12 * 1024 * 1024


class GuardError(ValueError):
    """A release policy failure. Never include untrusted input in a diagnostic."""


def require(ok, message):
    if not ok:
        raise GuardError(message)


class Snapshot(NamedTuple):
    commit: str | None
    version: str
    files: dict[str, bytes]


def _git(root, *args, data=None):
    # No filters, worktree reads, replacement refs, credential prompts or lazy fetch.
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0",
               GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1")
    result = subprocess.run(["git", "-c", "core.fsmonitor=false", *args], cwd=root,
                            input=data or b"", capture_output=True, env=env, timeout=60)
    require(result.returncode == 0, "Git could not read the selected local objects")
    return result.stdout


def _inventory(raw, index):
    blobs, dirs = {}, set()
    for record in raw.split(b"\0"):
        if not record:
            continue
        meta, _, path = record.partition(b"\t")
        name = path.decode("utf-8", "replace")
        fields = meta.split()
        require(len(fields) == 3, "Invalid Git entry")
        if index:
            mode, oid, stage = fields
            require(stage == b"0", "Unmerged index entry")
        else:
            mode, kind, oid = fields
            if kind == b"tree":
                require(mode == b"040000" and name in DIRECTORIES and name not in dirs,
                        "Unapproved tree directory")
                dirs.add(name)
                continue
            require(kind == b"blob", "Only regular tracked files are allowed")
        require(name in TRACKED, "Unapproved path in public snapshot")
        require(name not in blobs, "Duplicate path in public snapshot")
        require(mode == b"100644" and OID.fullmatch(oid), "Unexpected file mode or object ID")
        blobs[name] = oid
    require(blobs.keys() == TRACKED, "Public snapshot does not contain every required file")
    if not index:
        require(dirs == DIRECTORIES, "Incomplete Git directory inventory")
    return blobs


def _contents(root, blobs):
    # Bound the batch *before* loading any blobs. Use Git's canonical LF bytes.
    request = b"".join(oid + b"\n" for oid in blobs.values())
    headers = _git(root, "cat-file", "--batch-check", data=request).splitlines()
    require(len(headers) == len(blobs), "Incomplete object inventory")
    sizes = []
    for oid, header in zip(blobs.values(), headers):
        parts = header.split()
        require(len(parts) == 3 and parts[:2] == [oid, b"blob"] and parts[2].isdigit(),
                "Missing or invalid Git blob")
        size = int(parts[2])
        require(0 < size <= MAX_BLOB, "Empty or oversized file")
        sizes.append(size)
    require(sum(sizes) <= MAX_TOTAL, "Public snapshot exceeds size limit")
    batch = BytesIO(_git(root, "cat-file", "--batch", data=request))
    files = {}
    for name, header, size in zip(blobs, headers, sizes):
        require(batch.readline() == header + b"\n", "Inconsistent object header")
        content = batch.read(size)
        require(len(content) == size and batch.read(1) == b"\n", "Truncated Git object")
        files[name] = content
    require(not batch.read(1), "Unexpected Git object data")
    return files


# Patterns cover common accidental disclosures. Do not print a matching line.
_SENSITIVE = re.compile(
    rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|"
    rb"\b(?:gh[pousr]_|github_pat_|sk-|xox[baprs]-)[\w-]{16,}|"
    rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|"
    rb"\bBearer\s+[A-Za-z0-9._~+/-]{12,}|"
    rb"\beyJ[\w-]{12,}\.[\w-]{12,}\.[\w-]{10,}|"
    rb"\bhttps?://[^/\s<>]{1,200}@|"
    rb"[?&](?:access_token|token|password|api[_-]?key|sig(?:nature)?|x-amz-signature)=[^&\s]{4,}|"
    rb"(?:^|[^\w])(?:[\w-]{0,32}[_-])?(?:secret|password|passwd|token|api[_-]?key|private[_-]?key)"
    rb"""["']?\s*[:=]\s*(?:["'](?!test-only["'])[^"'\r\n]{4,}["']|[\w.+/~=-]{8,}[ \t]*$)|"""
    rb"""(?<!\w)[a-z]:[\\/]+(?!(?:program files|windows)["'])[\w\x80-\xff]|"""
    rb"/(?:home|users)/[^/\s]+/|"
    rb"(?m:^[ \t]*(?:confidential|internal[ _-]only|do[ _-]not[ _-]publish)\b)|"
    rb"version https://git-lfs\.github\.com/spec/v1|"
    rb"[A-Za-z0-9+/_-]{512,}",
    re.IGNORECASE | re.MULTILINE | re.ASCII,
)
_BINARY = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|\x25PDF-|SQLit[e] format 3|Ra[r]!")


def check_content(name, data):
    require(name in TRACKED, "Unapproved public file")
    if name == ICON:
        require(hashlib.sha256(data).hexdigest() == ICON_SHA256, "Artwork needs explicit review")
        return
    require(not _BINARY.search(data) and not zipfile.is_zipfile(BytesIO(data)),
            "Unexpected binary or archive in " + name)
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise GuardError("Non-UTF-8 file in " + name) from None
    require(not _SENSITIVE.search(data) and not re.search("仅供内部[使阅]|禁止[公外][开传]", text),
            "Review potentially sensitive content in " + name)


def _snapshot(root, raw, *, index=False, commit=None):
    files = _contents(root, _inventory(raw, index))
    for name, data in files.items():
        check_content(name, data)
    try:
        versions = [json.loads(files[n])["version"] for n in (
            PLUGIN + "plugin.json", PLUGIN + ".codex-plugin/plugin.json",
            PLUGIN + "creative/server/package.json", "tools/creative/package.json")]
        lock = json.loads(files["tools/creative/package-lock.json"])
        versions.extend([lock["version"], lock["packages"][""]["version"]])
    except (KeyError, ValueError, TypeError):
        raise GuardError("Invalid version metadata") from None
    version = versions[0]
    require(isinstance(version, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
            and all(v == version for v in versions), "Release versions do not agree")
    return Snapshot(commit, version, files)


def read_index(root=ROOT):
    return _snapshot(root, _git(root, "ls-files", "--stage", "--full-name", "-z"), index=True)


def read_tree(revision, root=ROOT):
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./-]{0,200}", revision), "Invalid revision")
    oid = _git(root, "rev-parse", "--verify", "--end-of-options", revision + "^{}").strip()
    require(OID.fullmatch(oid), "Invalid revision object")
    value = oid.decode("ascii")
    kind = _git(root, "cat-file", "-t", value).strip()
    require(kind in (b"tree", b"commit"), "Select a tree or a commit")
    raw = _git(root, "ls-tree", "--full-tree", "-r", "-t", "-z", value)
    return _snapshot(root, raw, commit=value if kind == b"commit" else None)


def canonical_zip(snapshot):
    """Deterministic across platforms. Bind even documentation-only commits."""
    require(snapshot.commit and OID.fullmatch(snapshot.commit.encode("ascii")),
            "ZIP creation and verification require a commit, not an index or a bare tree")
    out = BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        archive.comment = f"policy={POLICY_VERSION} commit={snapshot.commit}".encode("ascii")
        for name in sorted(ZIP_MEMBERS):
            entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, snapshot.files[name])
    return out.getvalue()


def regular(path):
    stat = path.lstat()
    return (not path.is_symlink() and path.is_file()
            and not (getattr(stat, "st_file_attributes", 0) & 0x400))


def verify_zip(snapshot, path):
    """Reject every unauthorized byte, including comments, extra fields and overlays."""
    path = Path(path)
    require(regular(path), "Release ZIP must be a regular file")
    canonical = canonical_zip(snapshot)
    with path.open("rb") as file:
        require(file.read(len(canonical) + 1) == canonical, "ZIP differs from the selected commit")
    return hashlib.sha256(canonical).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--index", action="store_true", help="Check all staged files")
    choice.add_argument("--tree", metavar="REV", help="Check a Git tree or approved commit")
    parser.add_argument("--zip", type=Path, help="Verify an exact ZIP against --tree COMMIT")
    args = parser.parse_args(argv)
    if args.index and args.zip:
        parser.error("--zip requires --tree COMMIT")
    snapshot = read_index() if args.index else read_tree(args.tree)
    result = dict(policy=POLICY_VERSION, version=snapshot.version, files=len(snapshot.files),
                  commit=snapshot.commit, source="index" if args.index else "tree")
    if args.zip:
        result.update(zip_sha256=verify_zip(snapshot, args.zip), members=len(ZIP_MEMBERS))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except GuardError as error:
        sys.exit(str(error))
    except (OSError, subprocess.SubprocessError) as error:
        sys.exit("Public snapshot check failed: " + type(error).__name__)
