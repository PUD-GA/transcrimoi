#!/usr/bin/env python3
"""Vérifier les trois paquets autonomes avant création d'une Release."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from transcrimoi import __version__
from transcrimoi.storage import read_json, sha256_file


PLATFORMS = {
    "windows-x86_64": ".zip",
    "macos-arm64": ".app.zip",
    "linux-x86_64": ".tar.gz",
}


def validate_assets(directory: Path) -> list[Path]:
    expected = set()
    archives = []
    for platform, suffix in PLATFORMS.items():
        base = f"transcrimoi-preview-{__version__}-{platform}"
        archive = directory / f"{base}{suffix}"
        checksum = directory / f"{archive.name}.sha256.json"
        report = directory / f"{base}-self-test.json"
        expected.update((archive.name, checksum.name, report.name))
        for path in (archive, checksum, report):
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Fichier de Release absent ou invalide : {path.name}")
        manifest = read_json(checksum)
        size = archive.stat().st_size
        if not 0 < size < 2 ** 31:
            raise ValueError(f"Archive vide ou dépassant la limite GitHub de 2 Gio : {archive.name}")
        if (not isinstance(manifest, dict)
                or manifest.get("file") != archive.name or manifest.get("bytes") != size
                or manifest.get("sha256") != sha256_file(archive)):
            raise ValueError(f"Taille ou empreinte incorrecte : {archive.name}")
        diagnostic = read_json(report)
        if (not isinstance(diagnostic, dict)
                or diagnostic.get("status") != "completed" or diagnostic.get("frozen") is not True
                or diagnostic.get("application") != __version__ or diagnostic.get("progress_protocol") != 1
                or diagnostic.get("icon_loaded") is not True):
            raise ValueError(f"Diagnostic du paquet non validé : {report.name}")
        archives.append(archive)
    if {path.name for path in directory.iterdir()} != expected:
        raise ValueError("Fichiers inattendus parmi les pièces jointes de la Release")
    return archives


def version_changes(path: Path | None = None) -> str:
    """Utiliser les notes de la version construite, pas celles d’une ancienne release."""
    text = (path if path is not None else ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    sections = re.split(r"^## ([^\s]+)[^\n]*\n", text, flags=re.MULTILINE)
    matches = [sections[index + 1].strip() for index in range(1, len(sections), 2)
               if sections[index] == __version__]
    if len(matches) != 1 or not matches[0]:
        raise ValueError(f"Notes de version absentes ou ambiguës dans CHANGELOG.md : {__version__}")
    # Les liens relatifs au dépôt ne fonctionnent pas depuis la page Releases.
    return re.sub(r"\]\((?!https?://|#)([^)]+)\)",
                  lambda match: f"](https://github.com/PUD-GA/transcrimoi/blob/v{__version__}/{match[1]})",
                  matches[0])


def download_table() -> str:
    labels = {"windows-x86_64": "Windows x86-64", "macos-arm64": "macOS Apple Silicon", "linux-x86_64": "Linux x86-64"}
    base = f"https://github.com/PUD-GA/transcrimoi/releases/download/v{__version__}"
    lines = ["| Plateforme | Application autonome |", "|---|---|"]
    for platform, suffix in PLATFORMS.items():
        filename = f"transcrimoi-preview-{__version__}-{platform}{suffix}"
        lines.append(f"| {labels[platform]} | [Télécharger `{suffix}`]({base}/{filename}) |")
    return "\n".join(lines)


def release_notes() -> str:
    return f"""# transcrimoi {__version__} — préversion autonome

Paquets de validation avec modèles inclus, non signés pour distribution et non notariés
sur macOS. Le code original de transcrimoi est sous Apache 2.0 ; les composants tiers
conservent leurs licences. Ce ne sont pas des installateurs qualifiés. L'audit des licences et les
essais sur machines propres restent à terminer ; ces paquets sont proposés pour des essais,
pas comme une distribution stable qualifiée.

## Changements et limites de cette version

{version_changes()}

## Télécharger et ouvrir

{download_table()}

Choisir l'archive de votre plateforme dans les pièces jointes (Assets), **pas** les
archives « Source code » ni les artefacts de rapports Actions. Une seule extraction :

- **Windows x86-64** : extraire le `.zip`, ouvrir le dossier `transcrimoi` et lancer
  `Transcrimoi.exe`, en conservant `_internal` à côté.
- **macOS Apple Silicon** : extraire le `.app.zip` avec l'Utilitaire d'archive de macOS,
  puis déplacer `transcrimoi.app` dans Applications si souhaité. Application non notariée ;
  une autorisation manuelle peut être nécessaire. Mac Intel non pris en charge.
- **Linux x86-64** : extraire le `.tar.gz` en conservant les permissions et les liens,
  puis lancer `transcrimoi/transcrimoi`.

Python, FFmpeg et les modèles sont embarqués. Aucun compte ni téléchargement de modèle
supplémentaire n'est nécessaire pour transcrire. Les bibliothèques système restent requises.
Chaque archive est accompagnée de sa taille et de son SHA-256 (`.sha256.json`).
Les rapports de diagnostic sont conservés dans les artefacts internes de CI.
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--notes", type=Path, required=True)
    args = parser.parse_args()
    try:
        archives = validate_assets(args.directory)
        notes = release_notes()
        args.notes.write_text(notes, encoding="utf-8")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"{len(archives)} archives vérifiées ; notes : {args.notes}")


if __name__ == "__main__":
    main()
