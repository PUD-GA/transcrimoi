#!/usr/bin/env python3
"""Compiler le moteur expérimental sans remplacer le runtime ou une release."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.prepare_backend import apply_ggml_patches, apply_native_patches
from transcrimoi.storage import read_json, sha256_file, write_json


def build_engine(work: Path, jobs: int) -> Path:
    if jobs < 1:
        raise ValueError("--jobs doit être positif")
    source = ROOT / "vendor/parakeet.cpp"
    lock = read_json(ROOT / "backend.lock.json")
    for directory, expected in ((source, lock["native"]["commit"]),
                                (source / "third_party/ggml", lock["native"]["ggml_commit"])):
        actual = subprocess.check_output(["git", "-C", str(directory), "rev-parse", "HEAD"], text=True).strip()
        if actual != expected:
            raise ValueError("Source native incompatible ; préparer d’abord le runtime verrouillé")
    work = work.resolve()
    reference = (ROOT / "build/native").resolve()
    if work == reference or work.is_relative_to(reference) or reference.is_relative_to(work):
        raise ValueError("Choisir un dossier distinct du runtime de référence build/native, sans chevauchement")
    apply_ggml_patches(source)
    apply_native_patches(source)
    engine_source = ROOT / "scripts/native/engine"
    options = [f"-D{key}={value}" for key, value in lock["native"]["cmake_options"].items()]
    subprocess.run(["cmake", "-S", str(source), "-B", str(work), *options,
                    f"-DTRANSCRIMOI_ENGINE_SOURCE_DIR={engine_source}"], check=True)
    subprocess.run(["cmake", "--build", str(work), "--config", "Release", "--parallel", str(jobs),
                    "--target", "transcrimoi-engine"], check=True)
    suffix = ".exe" if sys.platform == "win32" else ""
    candidates = [work / "transcrimoi-engine" / config / f"transcrimoi-engine{suffix}"
                  for config in ("Release", "")]
    binary = next((path for path in candidates if path.is_file()), None)
    if binary is None:
        raise FileNotFoundError("Moteur expérimental absent après compilation")
    diff = subprocess.check_output(["git", "-C", str(source), "diff", "--binary", "--",
                                    "CMakeLists.txt", "src", "examples/cli"])
    write_json(work / "engine-build.json", {
        "schema_version": 1, "experimental": True, "protocol_version": 1,
        "native_commit": lock["native"]["commit"], "ggml_commit": lock["native"]["ggml_commit"],
        "lock_sha256": sha256_file(ROOT / "backend.lock.json"),
        "native_patch_diff_sha256": hashlib.sha256(diff).hexdigest(),
        "ggml_patch_diff_sha256": hashlib.sha256(subprocess.check_output(
            ["git", "-C", str(source / "third_party/ggml"), "diff", "--binary"])).hexdigest(),
        "cmake_options": lock["native"]["cmake_options"],
        "sources": {path.relative_to(ROOT).as_posix(): sha256_file(path)
                    for path in sorted(engine_source.iterdir()) if path.is_file()},
        "binary": {"file": binary.relative_to(work).as_posix(), "sha256": sha256_file(binary)},
    })
    return binary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, default=ROOT / "build/unified-engine")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    print(f"Moteur expérimental : {build_engine(args.work_dir, args.jobs)}", flush=True)


if __name__ == "__main__":
    main()
