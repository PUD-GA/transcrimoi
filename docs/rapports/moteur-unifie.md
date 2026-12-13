# Moteur natif unifié — bilan de développement

Travail de la branche `feature/moteur-natif-unifie`, sans remplacement de la release
publique 0.5.0. Ce bilan remplace le plan de chantier et les journaux intermédiaires ;
leurs détails restent dans l’historique Git, notamment jusqu’au commit `2c54710`.
Les règles de fonctionnement sont dans l’[architecture](../architecture.md),
l’interface hôte dans le [contrat API](../api-cli.md).

## Objectif et choix retenus

Remplacer les deux exécutables d’inférence par **un seul worker natif**, sans
changer les modèles, les paramètres ni les neuf exports. Il appelle directement
parakeet.cpp : ce n’est pas un wrapper lançant les anciens CLI.

- L’inférence reste hors du processus Qt/Python pour isoler les crashs.
- ASR/VAD puis diarisation sont séquentiels, avec libération des ressources et
  réinitialisation du backend et des threads entre les phases.
- FFmpeg reste distinct pour préparer le WAV.
- Le contrôleur valide chaque résultat et sauvegarde son checkpoint avant
  d’acquitter le worker. Une transcription validée survit à un échec ultérieur.
- L’API CLI expose toute la chaîne sans Qt. L’exemple Node prépare une intégration
  tierce ; aucun module documentaire SonalPi n’est livré dans ce chantier.
- Le développement et les paquets expérimentaux restent séparés du chemin stable,
  sans repli silencieux ni migration automatique des anciens travaux.

Les versions parakeet.cpp/GGML, modèles et options CPU restent celles du
[`backend.lock.json`](../../backend.lock.json). Les modifications locales sont
versionnées sous forme de correctifs et tracées dans les manifestes de build.

## Conservation des résultats

Les premiers essais Linux ont comparé le worker aux deux anciens CLI, sur des
fixtures amont et des compositions synthétiques, sans média utilisateur :

| Cas | Durée | JSON ASR/diarisation et neuf exports |
|---|---:|---|
| Parole courte | 7,435 s | Identiques |
| Silence | 40 s | Identiques |
| Parole répétée à deux locuteurs | 70,815 s | Identiques |
| Parole entrecoupée de longs silences | 534,395 s | Identiques |

Le dernier cas produit **34 segments ASR** et exerce le décodage au-delà d’un seul
groupe. Ces comparaisons vérifient la conservation du comportement, pas la qualité
linguistique face à une référence humaine. Les mesures ponctuelles de temps et
mémoire ne constituent ni un benchmark ni une garantie de mémoire bornée.

## Contrôleur et API

Les essais couvrent un worker pour les deux phases, une seule phase manquante ou
aucun worker au réexport ; validation des artefacts ; reprise après panne ou
annulation ; refus de résultats corrompus et de versions incompatibles.

La progression, l’annulation et les checkpoints ont été testés avec de vrais
processus et modèles, en CLI, depuis Qt et depuis un client Node. Des doubles
explicitement identifiés complètent ces essais pour provoquer les erreurs difficiles
à reproduire. Ils ne sont pas présentés comme une validation de l’inférence.
Voir le [rapport API initial](api-cli-v1.md) et les [tests reproductibles](../../tests/README.md).

## Paquets et qualification CI

Le workflow `Unified preview` compile le worker et prépare les
[paquets GUI + CLI/API](../paquets-unifies.md), avec une seule copie des modèles.
Les diagnostics de l’archive extraite vérifient GUI, CLI sans Qt et client Node,
progression, annulation et réexport, avec un cwd hors du dépôt et sans Python/FFmpeg
hôte dans PATH. Les rapports restent séparés des artefacts d’application.

État des exécutions consultées lors de cette synthèse :

| Plateforme | Révision et résultat |
|---|---|
| Linux x86-64 | `2c54710` : tests et paquet réussis. |
| Windows x86-64 | `2c54710` : tests et paquet réussis après correction Unicode. |
| macOS ARM64 | `90cab2d` : tests et paquet réussis ; exécution `2c54710` annulée, runner indisponible. |

Références : [build `90cab2d`](https://github.com/PUD-GA/transcrimoi/actions/runs/49141343718)
et [build `2c54710`](https://github.com/PUD-GA/transcrimoi/actions/runs/49144851584).
Le job macOS de `2c54710` n’a pas démarré, faute de capacité des runners hébergés
GitHub ; ce n’est pas un échec de compilation ou de test. La même révision reste
donc à qualifier sur les trois systèmes.

Deux difficultés ont donné lieu à des corrections et tests de régression :

- **Alias de chemins** : noms courts Windows et `/var`/`private/var` macOS ont
  révélé des assertions qui comparaient des écritures différentes du même chemin.
  Les attentes ont été corrigées sans retirer les contrôles de confinement.
- **Modèles dans un chemin Unicode Windows** : la réouverture des poids Silero
  utilisait un chemin étroit après lecture de l’en-tête GGUF. Elle utilise désormais
  un chemin filesystem UTF-8 ; aucun poids ni calcul n’est modifié.

La dernière suite locale du correctif natif compte **351 tests, 2 ignorés, aucun
échec**, avec modèles réels et dossier temporaire aliasé. Le nouveau test charge
réellement le VAD depuis un chemin Unicode ; les deux cas ignorés nécessitent un
corpus privé non distribué.

## Limites avant diffusion

- Qualifier une même révision sur les trois OS, puis sur postes propres avec
  compte standard et médias réels ; les auto-tests de paquets utilisent du silence.
- Vérifier les contraintes des postes administrés, notamment Apex One. L’unification
  ne garantit pas la disparition des alertes et ne contourne pas l’antivirus.
- Préparer la signature d’éditeur et la notarisation macOS. La signature ad hoc
  technique n’est pas une signature de distribution.
- Décider explicitement d’une nouvelle release après validation. Les artefacts
  expérimentaux n’ont remplacé ni les téléchargements publics ni les anciens travaux.
