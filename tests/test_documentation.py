"""Cohérence des versions et des liens après rangement de la documentation."""
import re
import tomllib
import unittest
from urllib.parse import unquote, urlsplit

from tests.paths import ROOT
from transcrimoi import __version__
from scripts.prepare_release import version_changes


class DocumentationTests(unittest.TestCase):
    def test_project_runtime_and_release_notes_use_the_same_version(self):
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(config["project"]["version"], __version__)
        self.assertEqual(config["project"]["readme"], "README.md")
        self.assertTrue(version_changes())

    def test_apache_license_is_declared_and_included_in_distributions(self):
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(config["project"]["license"], "Apache-2.0")
        self.assertEqual(config["project"]["license-files"], ["LICENSE", "NOTICE"])
        license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("Version 2.0, January 2004", license_text)
        self.assertIn("END OF TERMS AND CONDITIONS", license_text)
        notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
        self.assertIn("Apache License, Version 2.0", notice)
        self.assertIn("MIT License", notice)
        self.assertIn("Copyright (c) 2026 the parakeet.cpp authors", notice)
        self.assertIn("retain their own", notice)
        manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
        self.assertIn("LICENSE NOTICE", manifest)

    def test_relative_documentation_links_resolve_inside_the_repository(self):
        documents = [ROOT / "README.md", ROOT / "CHANGELOG.md", *sorted((ROOT / "docs").rglob("*.md"))]
        documents += [ROOT / "tests" / name / "README.md" for name in ("", "models", "sources", "runs")]
        for path in documents:
            text = path.read_text(encoding="utf-8")
            for target in re.findall(r"\]\(([^)]+)\)", text):
                url = urlsplit(target)
                if url.scheme or url.netloc or not url.path:
                    continue
                resolved = (path.parent / unquote(url.path)).resolve()
                with self.subTest(document=str(path.relative_to(ROOT)), target=target):
                    self.assertTrue(resolved.is_relative_to(ROOT))
                    self.assertTrue(resolved.is_file(), f"Lien documentaire cassé : {target}")

    def test_completed_plan_is_not_required_by_the_source_distribution(self):
        self.assertFalse((ROOT / "Plan.md").exists())
        manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
        self.assertNotIn("Plan.md", manifest)
        self.assertIn("CHANGELOG.md", manifest)
        self.assertIn("*.patch", manifest)
        self.assertTrue((ROOT / "docs/architecture.md").is_file())
        self.assertTrue((ROOT / "docs/rapports/README.md").is_file())
