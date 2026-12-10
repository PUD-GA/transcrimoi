from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.prepare_release import PLATFORMS, download_table
from scripts.publish_release import publish_release, validate_release_tag
from tests.paths import ROOT
from transcrimoi import __version__
from transcrimoi.storage import sha256_file, write_json


class PublishReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.assets = self.root / "assets"
        self.assets.mkdir()
        for platform, suffix in PLATFORMS.items():
            base = f"transcrimoi-preview-{__version__}-{platform}"
            archive = self.assets / f"{base}{suffix}"
            archive.write_bytes(b"fake archive for publication tests")
            write_json(self.assets / f"{archive.name}.sha256.json", {
                "file": archive.name, "bytes": archive.stat().st_size, "sha256": sha256_file(archive),
            })
            write_json(self.assets / f"{base}-self-test.json", {
                "status": "completed", "frozen": True, "application": __version__, "progress_protocol": 1,
                "icon_loaded": True,
            })
        self.notes = self.root / "notes.md"
        self.notes.write_text("Release notes for test", encoding="utf-8")
        self.commit = "a" * 40
        self.tag = f"v{__version__}"
        self.remote_commit = self.commit
        self.remote_tag_exists = False
        self.release_exists = False
        self.upload_fails = False
        self.commands = []
        self.runner = patch("scripts.publish_release.subprocess.run", side_effect=self.run_command)
        self.runner.start()
        self.addCleanup(self.runner.stop)

    def run_command(self, args, **kwargs):
        self.commands.append(args)
        stdout, code = "", 0
        if args == ["git", "rev-parse", "HEAD"]:
            stdout = self.commit
        elif args == ["git", "rev-parse", "FETCH_HEAD^{commit}"]:
            stdout = self.remote_commit
        elif args[:2] == ["git", "ls-remote"]:
            stdout = "existing remote tag" if self.remote_tag_exists else ""
        elif args[:3] == ["gh", "release", "view"]:
            code = 0 if self.release_exists else 1
        elif args[:3] == ["gh", "release", "create"] and self.upload_fails:
            raise subprocess.CalledProcessError(1, args)
        return subprocess.CompletedProcess(args, code, stdout=stdout, stderr="")

    def publish(self, **kwargs):
        publish_release(self.assets, self.notes, self.commit, tag=self.tag, **kwargs)

    def test_manual_mode_creates_a_draft_without_internal_reports(self):
        self.publish()
        create = next(args for args in self.commands if args[:3] == ["gh", "release", "create"])
        self.assertIn("--draft", create)
        self.assertIn("--prerelease", create)
        self.assertNotIn("--verify-tag", create)
        for path in self.assets.iterdir():
            if path.name.endswith("-self-test.json"):
                self.assertNotIn(str(path), create)
            else:
                self.assertIn(str(path), create)
        self.assertFalse(any(args[:3] == ["gh", "release", "edit"] for args in self.commands))

    def test_tag_publication_verifies_commit_and_uploads_before_publishing(self):
        self.publish(existing_tag=True, publish=True)
        fetch = next(i for i, args in enumerate(self.commands) if args[:2] == ["git", "fetch"])
        create = next(i for i, args in enumerate(self.commands) if args[:3] == ["gh", "release", "create"])
        edit = next(i for i, args in enumerate(self.commands) if args[:3] == ["gh", "release", "edit"])
        self.assertLess(fetch, create)
        self.assertLess(create, edit)
        self.assertIn("--verify-tag", self.commands[create])
        self.assertEqual(self.commands[edit], ["gh", "release", "edit", self.tag, "--draft=false"])

    def test_upload_failure_never_publishes_partial_assets(self):
        self.upload_fails = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.publish(existing_tag=True, publish=True)
        self.assertFalse(any(args[:3] == ["gh", "release", "edit"] for args in self.commands))

    def test_a_moved_tag_is_rejected_without_creating_a_release(self):
        self.remote_commit = "b" * 40
        with self.assertRaisesRegex(ValueError, "commit testé"):
            self.publish(existing_tag=True, publish=True)
        self.assertFalse(any(args[0] == "gh" for args in self.commands))

    def test_manual_mode_cannot_reuse_an_existing_tag(self):
        self.remote_tag_exists = True
        with self.assertRaisesRegex(ValueError, "tag existe"):
            self.publish()
        self.assertFalse(any(args[0] == "gh" for args in self.commands))

    def test_an_existing_release_is_not_overwritten(self):
        self.release_exists = True
        with self.assertRaisesRegex(ValueError, "Release existe"):
            self.publish(existing_tag=True, publish=True)
        self.assertFalse(any(args[:3] == ["gh", "release", "create"] for args in self.commands))

    def test_missing_platform_prevents_any_remote_operation(self):
        next(self.assets.glob("*.zip")).unlink()
        with self.assertRaisesRegex(ValueError, "absent"):
            self.publish(existing_tag=True, publish=True)
        self.assertEqual(self.commands, [])

    def test_missing_internal_report_prevents_publication(self):
        next(self.assets.glob("*-self-test.json")).unlink()
        with self.assertRaisesRegex(ValueError, "absent"):
            self.publish()
        self.assertEqual(self.commands, [])

    def test_tag_and_checkout_must_match_the_release(self):
        with self.assertRaisesRegex(ValueError, "ne correspond pas"):
            validate_release_tag("v0.0.0")
        with self.assertRaisesRegex(ValueError, "checkout testé"):
            publish_release(self.assets, self.notes, "b" * 40, tag=self.tag)
        self.assertFalse(any(args[0] == "gh" for args in self.commands))

    def test_readme_has_the_same_direct_downloads_as_the_release(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        table = download_table()
        for platform, suffix in PLATFORMS.items():
            link = (f"https://github.com/PUD-GA/transcrimoi/releases/download/{self.tag}/"
                    f"transcrimoi-preview-{__version__}-{platform}{suffix}")
            self.assertIn(link, table)
            self.assertIn(link, readme)
