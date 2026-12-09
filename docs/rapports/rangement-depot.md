# Validation historique du rangement du dépôt

Ce rapport conserve la migration initiale et ses contrôles. Les nombres de tests
et les environnements décrivent cette opération, pas la release actuelle. Les
commandes courantes sont dans le [guide des tests](../../tests/README.md).

## Migration de l’arborescence

Ancien emplacement → nouvel emplacement :

- `CorpusSynth/` → `tests/sources/synth/` ;
- `CorpusReel/` → `tests/sources/reel/` ;
- `runs/WamaTipsIA/WamaTipsIA.wav` → `tests/sources/wamatipsia/WamaTipsIA.wav` ;
- `runs/` → `tests/runs/` (sous-dossiers `synth`, `reel`, `wamatipsia`) ;
- `scripts/{check_corpus,run_corpus,compare_ultra,smoke_gui}.py` → `tests/tools/` ;
- `experiments/` → `tests/experiments/` ;
- ancien modèle v3 et téléchargement Photon de `models/` → `tests/models/`.

Les fichiers source et résultats ont été déplacés sans changer leur contenu ; leurs
SHA-256 ont été contrôlés. Les anciens journaux, JSON de provenance et scripts ponctuels
archivés conservent leurs chemins historiques. **Ne pas les réécrire pour simuler une
reprise compatible** : un média déplacé a une nouvelle provenance. Pour un nouvel essai,
utiliser un nouveau dossier de sortie/travail. Les outils partageables ont, eux, été adaptés.

## Vérifications après rangement

- 93 tests réussis sous Linux/WSL avec les corpus locaux.
- 93 tests réussis depuis l’archive source sans corpus (2 ignorés explicitement).
- 93 tests réussis sous Windows depuis une copie sans données privées (3 ignorés).
- Trois CTest natifs ciblés réussis sous Linux.
- Contrôle du corpus : quatre paires et empreintes d’origine conservées.
- Essai réel Ultra du cas `4Etudiants`, test de silence via la fenêtre et comparaison
  v3/Ultra du premier extrait WamaTipsIA rejoués depuis les nouveaux emplacements.
- Roue et archive source Python construites et inspectées : ni médias, ni transcriptions,
  ni poids de modèles, ni journaux privés embarqués.

Les logs de ce contrôle sont sous `tests/runs/layout-*`, donc ignorés par Git.
Les 310 fichiers de corpus/résultats et les quatre fichiers de modèles expérimentaux
ont été contrôlés avant/après déplacement. Aucun fichier n’a été supprimé.
