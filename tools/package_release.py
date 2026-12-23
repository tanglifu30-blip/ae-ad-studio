"""Build the public marketplace from one approved Git commit, never the worktree."""
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

if __package__:
    from . import public_guard as guard
else:
    import public_guard as guard


def check_runtime(payload, version):
    """Only extract the archive just created from approved, exact member names."""
    with tempfile.TemporaryDirectory(prefix="marketplace-check-") as directory:
        scratch = Path(directory)
        with zipfile.ZipFile(BytesIO(payload)) as archive:
            guard.require(archive.namelist() == sorted(guard.ZIP_MEMBERS)
                          and archive.testzip() is None, "Archive integrity failure")
            archive.extractall(scratch)
        cli = scratch / guard.PLUGIN / "creative/server/cli.mjs"
        # Do not inherit node preload flags, account configuration or access tokens.
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "SYSTEMDRIVE"
        }}
        run = subprocess.run(["node", cli, "doctor"], cwd=scratch, timeout=40, env=env,
                             stdin=subprocess.DEVNULL, capture_output=True)
        guard.require(run.returncode == 0, "Packaged runtime failed to start")
        try:
            info = json.loads(run.stdout)
            valid = (info["version"] == info["service"]["version"] == version
                     and info["transport"] == "stdio" and set(info["tools"]) == {"get_creative_patterns", "get_creative_notes", "prepare_creative_handoff",
                     "build_storyboard", "check_compliance", "design_ae_openings"})
        except (KeyError, TypeError, ValueError):
            valid = False
        guard.require(valid, "Packaged runtime check failed")


def _check_directory(folder):
    for path in (*reversed(folder.parents), folder):
        if os.path.lexists(path):
            guard.require(path.is_dir() and not path.is_symlink()
                          and not getattr(path.lstat(), "st_file_attributes", 0) & 0x400,
                          "Output path must contain only regular directories")


def _same_or_new(path, expected):
    if not os.path.lexists(path):
        return False
    message = ("Existing release file differs or is not a regular file. Nothing was replaced. "
               "Choose a new version or --output-dir pointing to a fresh directory.")
    guard.require(guard.regular(path), message)
    with path.open("rb") as file:
        guard.require(file.read(len(expected) + 1) == expected, message)
    return True


def build(revision, output_dir, root=guard.ROOT):
    snapshot = guard.read_tree(revision, root)
    payload = guard.canonical_zip(snapshot)
    digest = hashlib.sha256(payload).hexdigest()
    folder = Path(os.path.abspath(output_dir))
    _check_directory(folder)
    archive = folder / f"ae-ad-studio-{snapshot.version}.zip"
    checksum = archive.with_suffix(".sha256")
    items = [(archive, payload), (checksum, f"{digest}  {archive.name}\n".encode("ascii"))]
    # Check both destinations before creating either. Never replace an older artifact.
    missing = [(path, data) for path, data in items if not _same_or_new(path, data)]
    check_runtime(payload, snapshot.version)
    folder.mkdir(exist_ok=True, parents=True)
    _check_directory(folder)
    for path, data in missing:
        with path.open("xb") as file:
            file.write(data)
    guard.require(guard.verify_zip(snapshot, archive) == digest
                  and _same_or_new(*items[1]), "Release verification failed")
    return archive, digest, snapshot.commit


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--commit", default="HEAD", help="Approved Git commit (default HEAD)")
    parser.add_argument("--output-dir", type=Path, default=guard.ROOT / "build")
    args = parser.parse_args(argv)
    archive, digest, commit = build(args.commit, args.output_dir)
    print(archive.name, len(guard.ZIP_MEMBERS), archive.stat().st_size, digest, commit)


if __name__ == "__main__":
    try:
        main()
    except guard.GuardError as error:
        sys.exit(str(error))
    except (OSError, subprocess.SubprocessError) as error:
        sys.exit("Release build failed: " + type(error).__name__)
