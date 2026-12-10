#!/usr/bin/env python3
"""Joindre les paquets validés à un brouillon ; publication uniquement sur demande."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.prepare_release import validate_assets
from transcrimoi import __version__


def validate_release_tag(tag: str) -> None:
    if tag != f"v{__version__}":
        raise ValueError(f"Le tag {tag!r} ne correspond pas à la version v{__version__}")


def output(*args: str) -> str:
    return subprocess.run(list(args), check=True, capture_output=True, text=True).stdout.strip()


def publish_release(directory: Path, notes: Path, commit: str, *, tag: str,
                    existing_tag: bool = False, publish: bool = False) -> None:
    validate_release_tag(tag)
    archives = validate_assets(directory)
    public_assets = [path for archive in archives
                     for path in (archive, directory / f"{archive.name}.sha256.json")]
    if not notes.is_file() or not notes.read_text(encoding="utf-8").strip():
        raise ValueError("Notes de release absentes ou vides")
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or output("git", "rev-parse", "HEAD") != commit:
        raise ValueError("Le commit à publier n’est pas celui du checkout testé")
    if existing_tag:
        # Un tag poussé est autorisé, mais jamais déplacé ou associé à un autre commit.
        subprocess.run(["git", "fetch", "--no-tags", "--depth=1", "origin", f"refs/tags/{tag}"], check=True)
        if output("git", "rev-parse", "FETCH_HEAD^{commit}") != commit:
            raise ValueError("Le tag distant ne désigne plus le commit testé")
    elif output("git", "ls-remote", "--tags", "origin", f"refs/tags/{tag}"):
        raise ValueError("Le tag existe déjà ; aucune réutilisation ou modification automatique")
    probe = subprocess.run(["gh", "release", "view", tag], capture_output=True, text=True)
    if probe.returncode == 0:
        raise ValueError("La Release existe déjà ; aucun écrasement automatique")

    # Valider les diagnostics en interne, mais ne publier que les archives et empreintes.
    args = ["gh", "release", "create", tag, *[str(path) for path in sorted(public_assets)],
            "--target", commit, "--title", f"transcrimoi {__version__} — préversion",
            "--draft", "--prerelease", "--notes-file", str(notes)]
    if existing_tag:
        args.append("--verify-tag")
    subprocess.run(args, check=True)
    if publish:
        subprocess.run(["gh", "release", "edit", tag, "--draft=false"], check=True)
    print(f"Release {'publiée' if publish else 'en brouillon'} : {tag}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--notes", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--existing-tag", action="store_true", help="Vérifier le tag poussé sur le commit testé")
    parser.add_argument("--publish", action="store_true", help="Rendre publique la préversion après téléversement")
    args = parser.parse_args()
    try:
        publish_release(args.directory, args.notes, args.commit, tag=args.tag,
                        existing_tag=args.existing_tag, publish=args.publish)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
