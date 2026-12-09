# Icône de Transcrimoi

- `Ico1Transcrimoi.png` : image originale fournie au projet, conservée sans modification.
- `transcrimoi.ico` : icône Windows, représentations de 16 à 256 pixels.
- `transcrimoi.icns` : icône macOS, représentations de 16 à 1024 pixels, Retina inclus.
- `../transcrimoi/assets/transcrimoi.png` : version 512 pixels utilisée par Qt et Linux,
  incluse dans les distributions Python et les paquets autonomes.

Après modification de l’original, régénérer les dérivés avec l’environnement GUI :

```bash
python scripts/prepare_icons.py
```

Le script utilise PySide6, sans dépendance de conversion supplémentaire. Les dérivés
sont versionnés : la construction d’un paquet ne dépend donc pas de la présence d’un
outil de conversion propre à Windows ou macOS. Le dessin et ses marges sont conservés.

Voir [l’intégration de l’icône](../docs/icone-application.md) pour les lanceurs et la
prise en compte par les différentes plateformes.
