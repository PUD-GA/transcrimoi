# Notes de version

Historique synthétique des ajouts. Les versions publiques sont des préversions ;
voir les [limites et conditions de distribution](docs/release.md).

## 0.5.0 — préversion

- Nouvelle icône pour la fenêtre Qt, l’exécutable Windows et l’application macOS,
  avec variantes multi-résolutions ([intégration](docs/icone-application.md)).
- Lanceur Linux ajouté au menu des applications avec `--install-desktop`.
- Crédits dans [AUTHORS.md](AUTHORS.md), inclus dans les distributions et les métadonnées Python.
- Vérification du chargement de l’icône dans le diagnostic des paquets autonomes.

## 0.4.0 — préversion

- Barre de progression globale et mesures détaillées : segments encodés et transcrits,
  durée audio analysée pour la distinction des locuteurs.
- Aperçus des neuf formats de restitution dans les infobulles du sélecteur.
- Licence Apache 2.0, documentation réorganisée et rapports historiques conservés.
- Publication par tag versionné après validation des trois plateformes, avec liens
  de téléchargement directs et contrôles des archives, empreintes et diagnostics.

## 0.3.0 — préversion

- Neuf formats de restitution : SRT, WebVTT, textes et exports tabulés, dont NVivo/ELAN.
- Réexport d’un résultat existant sans nouvelle inférence et adaptation de l’extension de destination.
- Archives autonomes téléchargeables directement depuis GitHub Releases sur les trois plateformes.
  Tag historique : `preview-v0.3.0-43883841129-1`.

## 0.2.0 — prototype

- Adoption de Fluid Speech Pro Q8_0 à la place de Parakeet Ultra F16.
- Filtrage des jetons `<unk>` dans les exports et cache de vérification des modèles.
- Premiers paquets autonomes avec Qt, FFmpeg et modèles inclus ; diagnostics et CI multiplateforme.

## 0.1.0 — prototype

- Transcription et diarisation locales sur CPU avec Parakeet Ultra, Silero VAD et Nemotron.
- Interface Qt : sélection ou dépôt d’un média, annulation et reprise par phase.
- Export SRT pour SonalPi2, CLI et préparation reproductible du moteur et des modèles.
