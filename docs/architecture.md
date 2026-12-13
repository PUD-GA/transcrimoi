# Architecture de transcrimoi

Ce document décrit le produit existant. Il remplace l’ancien plan de construction ;
les travaux réalisés restent consultables dans l’historique Git et les
[rapports de validation](rapports/README.md).

## Périmètre

Transcrimoi transforme un média local en transcription sur CPU, sans compte ni service
distant. Fluid Speech Pro Q8_0 assure la reconnaissance, Silero la détection de parole
et Nemotron la distinction des locuteurs, via parakeet.cpp/GGML.

La correction se fait dans l’outil destinataire. Le produit n’intègre ni éditeur,
lecteur synchronisé, traduction, résumé LLM, service web ou reconnaissance persistante
d’une personne. Le SRT SonalPi2 est le défaut parmi les neuf exports disponibles.

## Pipeline

```text
Interface Qt ou CLI
  → vérification du média, du moteur et des modèles
  → FFmpeg : WAV PCM mono 16 kHz sur disque
  → ASR + VAD : mots horodatés
  → diarisation progressive avec cache continu de locuteurs
  → attribution des mots et segmentation
  → publication du document choisi
```

Les phases lourdes sont séquentielles et exécutées dans des processus distincts :
leurs modèles ne sont pas maintenus simultanément en mémoire par Python.
Le fenêtrage du calcul ne garantit pas une mémoire totale bornée : le moteur natif
charge encore l’audio et des coupes ASR en mémoire.

Un [moteur unifié expérimental](plan-moteur-natif-unifie.md) peut être choisi
explicitement depuis les interfaces Python avec `--engine-build`. Son
[intégration J3](rapports/moteur-unifie-j3.md) conserve le même contrôleur, mais
supervise les phases natives dans un processus commun avec acquittement après
chaque checkpoint. Le mode par défaut et les paquets publics ne sont pas migrés.

## Responsabilités

| Module | Rôle |
|---|---|
| `gui.py` | Fenêtre, thread de travail et signaux Qt ; aucun calcul d’inférence. |
| `__main__.py` | CLI de transcription, validation, réexport et vérification. |
| `job.py` | Orchestration, provenance, verrou de travail et checkpoints validés. |
| `backend.py` | Adaptation des runtimes natifs, contrôle d’intégrité et sélection explicite du moteur unifié expérimental. |
| `process.py`, `progress.py` | Sous-processus sans shell, journaux, progression et arrêt des enfants. |
| `engine_process.py`, `engine_protocol.py` | Session du moteur unifié opt-in, validation des événements et ACK après checkpoint. |
| `model_verification.py` | SHA-256 des modèles et cache local des contrôles réussis. |
| `schema.py` | Validation des mots, tours de parole et résultats internes. |
| `assignment.py` | Filtrage exact de `<unk>`, attribution contextuelle et segmentation. |
| `srt.py`, `exports.py` | Contrat SRT et neuf restitutions du même résultat interne. |
| `storage.py` | Empreintes et écritures atomiques. |
| `runtime.py`, `desktop_check.py` | Ressources source/gelées, caches utilisateur et diagnostic embarqué. |

Ces modules se trouvent dans `transcrimoi/`. Le noyau n’importe ni Qt, ni les outils
`tests/` ou `scripts/`, ni une pile Python d’inférence.

## Intégrité et reprise

- Source, versions, binaires, modèles et paramètres participent à la provenance.
- Une étape n’est réutilisée qu’après validation de sa compatibilité et de son artefact.
- La reprise se fait entre les phases, jamais au milieu d’un calcul natif interrompu.
- Les temps restent dans le repère du média original ; aucun silence n’est supprimé
  définitivement pour raccourcir la chronologie.
- Les sorties natives sont conservées ; les marqueurs omis sont tracés dans le résultat.
- Les documents existants et la source sont protégés. La publication du résultat est
  atomique ; la fenêtre ne propose aucune option d’écrasement.

L’attribution, les cas indéterminés et les chevauchements sont définis par le
[contrat SRT](contrat-srt.md), pas par une hypothèse sur le nombre de personnes.
Le JSON interne sert à la reprise et au réexport, pas à synchroniser des corrections.

## Construction et distribution

`backend.lock.json` fige les modèles, leurs empreintes et le commit natif.
`scripts/prepare_backend.py` prépare le runtime et applique les correctifs GGML et
le correctif local de progression. Le manifeste enregistre les binaires finaux et
la capacité de progression détaillée.

`scripts/build_desktop.py` construit le paquet autonome avec Python, Qt, FFmpeg,
les moteurs, les trois modèles et les notices. Les corpus, anciens modèles,
environnements et résultats locaux ne sont pas embarqués. Les caches d’un paquet
gelé sont écrits dans l’espace utilisateur, jamais dans ses ressources.

Voir la [procédure de release](release.md), les [paquets autonomes](paquets-autonomes.md)
et les [composants tiers](composants-tiers.md). Les limites non résolues doivent rester
annoncées ; une préversion n’est pas une qualification sur machines propres.
