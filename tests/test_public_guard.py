"""Offline release drills. Git writes only to a disposable repository and index."""
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import package_release as package
from tools import public_guard as guard


class PublicGuardTests(unittest.TestCase):
    @classmethod
    def git(cls, *args, data=b""):
        return subprocess.run(["git", *args], cwd=cls.repo, input=data, check=True,
                              capture_output=True, timeout=30).stdout.strip()

    @classmethod
    def blob(cls, content):
        return cls.git("hash-object", "-w", "--stdin", data=content).decode("ascii")

    @classmethod
    def update(cls, changes):
        records = b"".join(f"{mode} {oid}\t{name}\0".encode()
                           for name, mode, oid in changes)
        cls.git("update-index", "-z", "--index-info", data=records)

    @classmethod
    def commit_object(cls, tree, note):
        # Synthetic, unreferenced fixture. No hooks, branch moves or real identity.
        identity = "Fixture <fixture@example.invalid> 1700000000 +0000"
        raw = f"tree {tree}\nauthor {identity}\ncommitter {identity}\n\n{note}\n"
        return cls.git("hash-object", "-t", "commit", "-w", "--stdin", data=raw.encode()).decode()

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="release drill ")
        cls.addClassCleanup(temp.cleanup)
        cls.repo = Path(temp.name).resolve()
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        settings = patch.dict(os.environ, env, clear=True)
        settings.start()
        cls.addClassCleanup(settings.stop)
        cls.git("init", "-q", "--template=")
        cls.sample = cls.blob(b"synthetic public content\n")
        icon = cls.blob((guard.ROOT / guard.ICON).read_bytes())
        metadata = {"version": "1.2.3", "packages": {"": {"version": "1.2.3"}}}
        manifest = cls.blob(json.dumps(metadata).encode())
        objects = {name: cls.sample for name in guard.TRACKED}
        for name in objects:
            if name.endswith(("/plugin.json", "/package.json", "/package-lock.json")):
                objects[name] = manifest
        objects[guard.ICON] = icon
        cls.update((name, "100644", oid) for name, oid in objects.items())
        cls.tree = cls.git("write-tree").decode("ascii")
        cls.commit = cls.commit_object(cls.tree, "baseline")
        cls.baseline = guard.read_tree(cls.commit, cls.repo)

    def setUp(self):
        self.git("read-tree", self.tree)
        temp = tempfile.TemporaryDirectory(dir=self.repo)
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)

    def test_policy_inventory_and_identical_git_bytes(self):
        self.assertEqual((guard.POLICY_VERSION, len(guard.TRACKED), len(guard.ZIP_MEMBERS)),
                         (3, 155, 106))
        self.assertTrue(guard.ZIP_MEMBERS < guard.TRACKED)
        self.assertEqual(guard.read_index(self.repo).files, self.baseline.files)
        tree = guard.read_tree(self.tree, self.repo)
        self.assertEqual(tree.files, self.baseline.files)
        self.assertIsNone(tree.commit)
        with self.assertRaises(guard.GuardError):
            guard.canonical_zip(tree)

    def test_unlisted_runtime_file_blocks_index_and_tree_without_echoing_path(self):
        name = guard.PLUGIN + "skills/ae-ad-studio/scripts/extra.py"
        self.update([(name, "100644", self.sample)])
        tree = self.git("write-tree").decode("ascii")
        for inspect in (lambda: guard.read_index(self.repo), lambda: guard.read_tree(tree, self.repo)):
            with self.assertRaises(guard.GuardError) as error:
                inspect()
            self.assertNotIn(name, str(error.exception))

    def test_deletion_links_executable_and_submodule_rejected(self):
        for mode, oid in [("0", "0" * len(self.sample)), ("120000", self.sample),
                          ("100755", self.sample), ("160000", self.commit)]:
            with self.subTest(mode=mode):
                self.git("read-tree", self.tree)
                self.update([("README.md", mode, oid)])
                with self.assertRaises(guard.GuardError):
                    guard.read_index(self.repo)
                tree = self.git("write-tree").decode("ascii")
                with self.assertRaises(guard.GuardError):
                    guard.read_tree(tree, self.repo)

    def test_rejects_unmerged_and_malformed_paths(self):
        for record in [b"100644 " + self.sample.encode() + b" 2\tREADME.md\0",
                       b"100644 " + self.sample.encode() + b" 0\t../README.md\0",
                       b"100644 " + self.sample.encode() + b" 0\treadme.MD\0"]:
            with self.assertRaises(guard.GuardError):
                guard._inventory(record, True)

    def test_staged_data_is_checked_even_when_worktree_looks_clean(self):
        (self.repo / "README.md").write_text("public", encoding="utf-8")
        marker = b"gh" + b"p_" + b"Z" * 35
        self.update([("README.md", "100644", self.blob(marker))])
        with self.assertRaises(guard.GuardError) as error:
            guard.read_index(self.repo)
        self.assertNotIn(marker.decode(), str(error.exception))
        bad = self.commit_object(self.git("write-tree").decode(), "changed")
        with self.assertRaises(guard.GuardError):
            guard.read_tree(bad, self.repo)
        self.assertEqual(guard.read_tree(self.commit, self.repo), self.baseline)

    def test_sensitive_content_and_disguised_binary(self):
        nested = BytesIO()
        with zipfile.ZipFile(nested, "w") as archive:
            archive.writestr("sample.txt", b"fixture")
        for data in (
            b"-----BEGIN " + b"PRIVATE KEY-----", b"api_" + b"key = 'example-value'",
            b"Authorization: Bearer " + b"a" * 24, b"sk-" + b"0" * 32,
            b"https://example.invalid/?tok" + b"en=test-value",
            b"https://" + b"test:fixture@" + b"example.invalid",
            b"X:" + b"/Us" + b"ers/person/source", b"/home/" + b"example/file",
            b"internal" + b" only", b"version https://" + b"git-lfs.github.com/spec/v1",
            b"test\0data", b"bad utf8 \xfe", b"Z" * 700, b"cover\n" + nested.getvalue(),
        ):
            with self.assertRaises(guard.GuardError):
                guard.check_content("README.md", data)
        with self.assertRaises(guard.GuardError):
            guard.check_content(guard.ICON, self.baseline.files[guard.ICON] + b"extra")

    def test_wrong_metadata_and_size_budget_rejected(self):
        with patch.object(guard, "MAX_BLOB", 10), self.assertRaises(guard.GuardError):
            guard.read_index(self.repo)
        with patch.object(guard, "MAX_TOTAL", 100), self.assertRaises(guard.GuardError):
            guard.read_index(self.repo)
        name = guard.PLUGIN + "plugin.json"
        self.update([(name, "100644", self.blob(b'{"version":"1.2.4"}'))])
        with self.assertRaises(guard.GuardError):
            guard.read_index(self.repo)

    def test_zip_exact_members_metadata_and_commit(self):
        data = guard.canonical_zip(self.baseline)
        self.assertEqual(data, guard.canonical_zip(guard.read_tree(self.commit, self.repo)))
        with zipfile.ZipFile(BytesIO(data)) as archive:
            self.assertEqual(archive.namelist(), sorted(guard.ZIP_MEMBERS))
            for entry in archive.infolist():
                self.assertEqual(entry.external_attr >> 16, 0o100644)
                self.assertEqual(archive.read(entry), self.baseline.files[entry.filename])
                self.assertFalse(entry.extra or entry.comment)
        target = self.out / "test.zip"
        target.write_bytes(data)
        self.assertEqual(guard.verify_zip(self.baseline, target), hashlib.sha256(data).hexdigest())
        other = self.commit_object(self.tree, "same content, different commit")
        with self.assertRaises(guard.GuardError):
            guard.verify_zip(guard.read_tree(other, self.repo), target)

    def test_zip_overlay_comment_extra_attributes_and_member_pollution(self):
        clean = guard.canonical_zip(self.baseline)
        target = self.out / "test.zip"
        for payload in (b"leading" + clean, clean + b"trailing", clean[:-1]):
            target.write_bytes(payload)
            with self.assertRaises(guard.GuardError):
                guard.verify_zip(self.baseline, target)
        for kind in ("comment", "member", "extra", "symlink", "bytes", "omitted"):
            with self.subTest(kind=kind):
                with zipfile.ZipFile(BytesIO(clean)) as src, zipfile.ZipFile(target, "w") as dst:
                    dst.comment = src.comment + (b"extra" if kind == "comment" else b"")
                    for i, entry in enumerate(src.infolist()):
                        raw = src.read(entry)
                        if i == 0:
                            if kind == "omitted":
                                continue
                            if kind == "extra":
                                entry.extra = b"\x99\x99\x01\x00X"
                            if kind == "symlink":
                                entry.external_attr = 0o120777 << 16
                            if kind == "bytes":
                                raw += b"!"
                        dst.writestr(entry, raw)
                    if kind == "member":
                        dst.writestr("unexpected.txt", b"sample")
                with self.assertRaises(guard.GuardError):
                    guard.verify_zip(self.baseline, target)

    @patch.object(package, "check_runtime")
    def test_packaging_uses_commit_despite_untracked_modified_and_staged_files(self, doctor):
        runtime = self.repo / guard.PLUGIN
        runtime.mkdir(parents=True, exist_ok=True)
        (runtime / "plugin.json").write_bytes(b"uncommitted")
        (runtime / "extra.py").write_bytes(b"untracked")
        self.update([("staged.txt", "100644", self.sample)])
        path, digest, commit = package.build(self.commit, self.out, self.repo)
        self.assertEqual(commit, self.commit)
        self.assertEqual(path.name, "ae-ad-studio-1.2.3.zip")
        self.assertEqual(path.read_bytes(), guard.canonical_zip(self.baseline))
        self.assertEqual(path.with_suffix(".sha256").read_bytes(), f"{digest}  {path.name}\n".encode())
        doctor.assert_called_once_with(path.read_bytes(), "1.2.3")
        self.assertEqual(package.build(self.commit, self.out, self.repo), (path, digest, commit))

    @patch.object(package, "check_runtime")
    def test_mismatched_existing_archive_or_checksum_is_preserved(self, doctor):
        for suffix in ("zip", "sha256"):
            folder = self.out / suffix
            folder.mkdir()
            old = folder / ("ae-ad-studio-1.2.3." + suffix)
            old.write_bytes(b"existing")
            with self.assertRaisesRegex(guard.GuardError, "--output-dir"):
                package.build(self.commit, folder, self.repo)
            self.assertEqual(list(folder.iterdir()), [old])
            self.assertEqual(old.read_bytes(), b"existing")
        doctor.assert_not_called()

    @patch.object(package, "check_runtime", side_effect=guard.GuardError("synthetic failure"))
    def test_doctor_failure_leaves_output_empty(self, doctor):
        with self.assertRaises(guard.GuardError):
            package.build(self.commit, self.out, self.repo)
        self.assertFalse(list(self.out.iterdir()))


if __name__ == "__main__":
    unittest.main()
