#!/usr/bin/env python3
"""Dériver les icônes de distribution du PNG original, sans modifier le dessin."""
from pathlib import Path
import struct
import sys

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage

ROOT = Path(__file__).resolve().parents[1]


def prepare_icons(root: Path = ROOT) -> None:
    source = root / "icones/Ico1Transcrimoi.png"
    image = QImage(str(source))
    if image.isNull() or image.width() != image.height() or image.width() < 1024:
        raise ValueError(f"PNG carré d’au moins 1024 pixels attendu : {source}")

    def png(size: int) -> bytes:
        scaled = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_ARGB32)
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not scaled.save(buffer, "PNG"):
            raise RuntimeError(f"Impossible de générer l’icône {size} pixels")
        return bytes(data)

    images = {size: png(size) for size in (16, 24, 32, 48, 64, 128, 256, 512, 1024)}
    resources = root / "transcrimoi/assets"
    resources.mkdir(parents=True, exist_ok=True)
    (resources / "transcrimoi.png").write_bytes(images[512])

    sizes = (16, 24, 32, 48, 64, 128, 256)
    offset = 6 + 16 * len(sizes)
    entries = []
    for size in sizes:
        data = images[size]
        entries.append(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    (root / "icones/transcrimoi.ico").write_bytes(
        struct.pack("<HHH", 0, 1, len(sizes)) + b"".join(entries) + b"".join(images[size] for size in sizes))

    # Conteneur ICNS avec représentations PNG standard, y compris Retina 1024 px.
    types = ((b"icp4", 16), (b"icp5", 32), (b"icp6", 64), (b"ic07", 128),
             (b"ic08", 256), (b"ic09", 512), (b"ic10", 1024))
    chunks = b"".join(kind + struct.pack(">I", len(images[size]) + 8) + images[size] for kind, size in types)
    (root / "icones/transcrimoi.icns").write_bytes(b"icns" + struct.pack(">I", len(chunks) + 8) + chunks)


if __name__ == "__main__":
    try:
        prepare_icons()
    except (ValueError, RuntimeError) as error:
        sys.exit(str(error))
