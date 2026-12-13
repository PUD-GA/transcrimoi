import os
from pathlib import Path
import shutil
import tempfile
import unittest

from transcrimoi.backend import UnifiedBackend
from transcrimoi.storage import read_json, sha256_file, write_json


class UnifiedBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.build = self.root / "build/experimental"
        self.build.mkdir(parents=True)
        (self.root / "models").mkdir()
        models = {}
        for role in ("asr", "diarization", "vad"):
            path = self.root / "models" / f"{role}.gguf"
            path.write_bytes(b"not a real model")
            models[role] = {"file": path.name, "sha256": sha256_file(path), "size": path.stat().st_size}
        self.lock_path = self.root / "backend.lock.json"
        write_json(self.lock_path, {"native": {"commit": "native-pin", "ggml_commit": "ggml-pin",
                                             "cmake_options": {"GGML_NATIVE": "OFF"}}, "models": models})
        self.binary = self.build / "engine"
        self.binary.write_bytes(b"not a real executable")
        self.manifest_path = self.build / "engine-build.json"
        self.manifest = {"schema_version": 1, "experimental": True, "protocol_version": 1,
                         "lock_sha256": sha256_file(self.lock_path), "native_commit": "native-pin",
                         "ggml_commit": "ggml-pin", "cmake_options": {"GGML_NATIVE": "OFF"},
                         "binary": {"file": "engine", "sha256": sha256_file(self.binary)}}
        write_json(self.manifest_path, self.manifest)

    def load(self, **kwargs):
        return UnifiedBackend.verified(self.root, self.manifest_path, **kwargs)

    def test_legacy_manifest_and_binaries_are_not_required(self):
        backend = self.load()
        self.assertEqual(backend.engine, self.binary.resolve())
        self.assertEqual(backend.provenance["runtime"], "unified")
        self.assertEqual(backend.provenance["engine_protocol"], 1)
        self.assertFalse((self.root / "build/backend.json").exists())

    @unittest.skipUnless(os.name == "posix", "Alias par lien symbolique sans privilèges POSIX")
    def test_directory_aliases_produce_canonical_paths_without_weakening_containment(self):
        alias = self.root / "alias été"
        alias.symlink_to(self.root.resolve(), target_is_directory=True)
        backend = UnifiedBackend.verified(alias, alias / "build/experimental/engine-build.json")
        self.assertEqual(backend.engine, self.binary.resolve())
        self.assertEqual(backend.asr_model.parent, (self.root / "models").resolve())
        self.assertEqual(backend.engine_command(alias / "request.json"),
                         [str(self.binary.resolve()), "run", "--request", str((self.root / "request.json").resolve())])
        request = backend.request(alias / "audio.wav", alias / "work", run_id="a" * 32,
                                  job_id="b" * 64, phases=("asr",), threads=4)
        self.assertEqual(request["audio_path"], str((self.root / "audio.wav").resolve()))
        self.assertEqual(request["work_dir"], str((self.root / "work").resolve()))
        # Un lien vers un fichier réellement extérieur n'est pas un alias autorisé.
        outside = self.root / "outside-engine"
        outside.write_bytes(self.binary.read_bytes())
        (self.build / "escaped-engine").symlink_to(outside.resolve())
        write_json(self.manifest_path, {**self.manifest,
                                      "binary": {"file": "escaped-engine", "sha256": sha256_file(outside)}})
        with self.assertRaisesRegex(ValueError, "hors du dossier"):
            UnifiedBackend.verified(alias, alias / "build/experimental/engine-build.json")

    def test_changed_binary_and_model_are_rejected(self):
        self.binary.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "modifié"):
            self.load()
        self.binary.write_bytes(b"not a real executable")
        (self.root / "models/asr.gguf").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.load()

    def test_incompatible_versions_pins_options_and_lock_are_rejected(self):
        for change in ({"protocol_version": 2}, {"protocol_version": True}, {"schema_version": True},
                       {"experimental": False}, {"native_commit": "other"}, {"ggml_commit": "other"},
                       {"cmake_options": {}}, {"lock_sha256": "wrong"}):
            with self.subTest(change=change):
                write_json(self.manifest_path, {**self.manifest, **change})
                with self.assertRaises(ValueError):
                    self.load()

    def test_binary_cannot_escape_build_directory(self):
        for name in (str(self.root / "outside"), "../outside", ""):
            with self.subTest(name=name):
                write_json(self.manifest_path, {**self.manifest, "binary": {"file": name}})
                with self.assertRaises(ValueError):
                    self.load()

    def test_configured_model_directory_is_independent_of_project_location(self):
        configured = self.root / "shared-models"
        shutil.move(self.root / "models", configured)
        backend = self.load(models_dir=configured)
        self.assertEqual(backend.asr_model.parent, configured.resolve())
        self.assertEqual(backend.diar_model.parent, configured.resolve())

    def test_model_path_cannot_escape_configured_directory(self):
        lock = read_json(self.lock_path)
        lock["models"]["asr"]["file"] = "../outside.gguf"
        write_json(self.lock_path, lock)
        self.manifest["lock_sha256"] = sha256_file(self.lock_path)
        write_json(self.manifest_path, self.manifest)
        with self.assertRaisesRegex(ValueError, "hors du dossier"):
            self.load()

    def test_request_contains_only_models_for_missing_phases(self):
        backend = self.load()
        for phases, expected in ((("asr",), {"asr", "vad"}), (("diarization",), {"diarization"}),
                                 (("asr", "diarization"), {"asr", "vad", "diarization"})):
            request = backend.request(self.root / "audio.wav", self.root / "work", run_id="a" * 32,
                                      job_id="b" * 64, phases=phases, threads=4)
            self.assertEqual(set(request["models"]), expected)
            self.assertEqual(request["phases"], list(phases))
        self.assertEqual(backend.engine_command(self.root / "request.json"),
                         [str(self.binary.resolve()), "run", "--request", str((self.root / "request.json").resolve())])
        for threads in (True, 0, 1025):
            with self.assertRaises(ValueError):
                backend.request(self.root / "audio.wav", self.root / "work", run_id="a" * 32,
                                job_id="b" * 64, phases=("asr",), threads=threads)
