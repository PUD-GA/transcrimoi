from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.build_unified_engine import build_engine
from transcrimoi.storage import read_json, sha256_file, write_json


class BuildUnifiedEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.work = self.root / "build/experimental"
        write_json(self.root / "backend.lock.json", {
            "native": {"commit": "a" * 40, "ggml_commit": "b" * 40,
                       "cmake_options": {"GGML_NATIVE": "OFF"}},
        })
        self.root_patch = patch("scripts.build_unified_engine.ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)

    def test_bad_parallelism_does_not_run_tools(self):
        with patch("scripts.build_unified_engine.subprocess.check_output") as git:
            with self.assertRaisesRegex(ValueError, "positif"):
                build_engine(self.work, 0)
        git.assert_not_called()

    def test_mismatched_pin_does_not_patch_or_build(self):
        with patch("scripts.build_unified_engine.subprocess.check_output", return_value="c" * 40), \
                patch("scripts.build_unified_engine.apply_native_patches") as patches, \
                patch("scripts.build_unified_engine.subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "incompatible"):
                build_engine(self.work, 2)
        patches.assert_not_called()
        run.assert_not_called()

    def test_reference_build_directory_cannot_be_replaced(self):
        for work in (self.root / "build/native", self.root / "build/native/nested", self.root / "build", self.root):
            with self.subTest(work=work), \
                    patch("scripts.build_unified_engine.subprocess.check_output", side_effect=["a" * 40, "b" * 40]), \
                    patch("scripts.build_unified_engine.apply_native_patches") as patches:
                with self.assertRaisesRegex(ValueError, "distinct"):
                    build_engine(work, 2)
            patches.assert_not_called()

    def test_experimental_manifest_traces_binary_sources_and_patches(self):
        source = self.root / "scripts/native/engine"
        source.mkdir(parents=True)
        (source / "main.cpp").write_text("// explicit test source\n")
        suffix = ".exe" if sys.platform == "win32" else ""
        binary = self.work / "transcrimoi-engine/Release" / f"transcrimoi-engine{suffix}"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"not a real executable")
        with patch("scripts.build_unified_engine.subprocess.check_output",
                   side_effect=["a" * 40, "b" * 40, b"native diff", b"ggml diff"]), \
                patch("scripts.build_unified_engine.apply_native_patches"), \
                patch("scripts.build_unified_engine.apply_ggml_patches"), \
                patch("scripts.build_unified_engine.subprocess.run") as run:
            result = build_engine(self.work, 2)
        self.assertEqual(result, binary.resolve())
        self.assertEqual(run.call_count, 2)
        self.assertIn(f"-DTRANSCRIMOI_ENGINE_SOURCE_DIR={source}", run.call_args_list[0].args[0])
        manifest = read_json(self.work / "engine-build.json")
        self.assertTrue(manifest["experimental"])
        self.assertEqual(manifest["binary"]["sha256"], sha256_file(binary))
        self.assertEqual(manifest["sources"]["scripts/native/engine/main.cpp"], sha256_file(source / "main.cpp"))
        self.assertFalse((self.root / "build/backend.json").exists())
