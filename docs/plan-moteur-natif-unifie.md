# Plan de travail — moteur natif unifié

**Statut : J1/J2, intégration J3 et API CLI v1 expérimentaux sous Linux ; packaging J4 et CI préparés, builds multiplateformes encore à valider. Aucune migration livrée en release.**

Branche : `feature/moteur-natif-unifie`.

Ce document décrit une cible. L’[architecture actuelle](architecture.md) reste la
référence du fonctionnement livré jusqu’à la validation et à la migration.

## 1. Objectif utilisateur

Après un clic sur **Transcrire**, la préparation audio, la transcription, la
distinction des locuteurs et l’export s’enchaînent sans intervention. La fenêtre
reste réactive, indique une progression réelle et permet d’annuler le traitement.
Une reprise réutilise les étapes terminées, compatibles et validées.

Réduire le nombre de programmes natifs distincts lancés pendant le traitement :
remplacer `parakeet-cli` et `diarize` par **un seul moteur**, lancé **une seule fois**
par traitement nécessitant de l’inférence. Le moteur appelle directement les
fonctions natives ; il ne relance pas les deux anciens exécutables.

Cette évolution n’est pas un contournement antivirus. Elle ne garantit pas la
suppression des alertes de réputation ou de comportement, notamment avec Trend
Micro Apex One. La validation des fichiers, le traitement des faux positifs et la
signature de code constituent un chantier distinct, nécessaire pour la distribution.

## 2. Périmètre et invariants

### Inclus

- Un moteur CPU commun sur Windows, Linux et macOS Apple Silicon.
- Les modèles, paramètres, découpage VAD et modes de calcul actuels.
- Une exécution ASR puis diarisation dans le même processus natif.
- Le chargement séquentiel des modèles et la libération explicite des ressources.
- Les journaux, erreurs exploitables, progression, annulation et checkpoints.
- La reprise après une transcription terminée, sans refaire cette transcription.
- L’intégrité du moteur, des modèles et des artefacts, et la traçabilité du build.
- Un cœur indépendant de Qt et un contrat CLI préparant une intégration tierce,
  notamment dans SonalPi/Electron, sans développer cette intégration maintenant.

### Hors périmètre initial

- Pas d’inférence dans le processus Qt : un crash natif doit rester isolé.
- Pas de service permanent, port réseau ou serveur local.
- Pas de remplacement des modèles, nouveau backend GPU ou changement d’exports.
- Pas de suppression du contrôle antivirus ou d’exclusion générale de dossiers.
- FFmpeg reste un programme séparé pour la conversion audio. Le paquet n’est donc
  pas un « exécutable unique » pour l’ensemble de ses fonctions.
- Pas de reprise au milieu d’un calcul ASR ou de diarisation.
- Pas de module SonalPi, de code Electron ni d’installateur dédié à un logiciel tiers
  dans ce chantier ; Transcrimoi reste un produit indépendant.

### Résultats à préserver

Les mots, horodatages, tours de parole et exports doivent respecter les contrats
actuels. Un éventuel écart numérique natif doit être mesuré et expliqué, jamais
accepté simplement parce que la nouvelle interface fonctionne. Aucun document
existant ou média source ne doit être écrasé.

## 3. Architecture cible

```text
Interface Qt / CLI
  → contrôleur Python : intégrité, provenance, verrou de travail
  → FFmpeg : WAV mono 16 kHz, si la conversion n’est pas déjà validée
  → transcrimoi-engine[.exe] : un démarrage pour les phases manquantes
      → ASR + VAD, si nécessaire
      → résultat ASR sur disque, validation et checkpoint par Python
      → libération des ressources ASR et VAD
      → diarisation, si nécessaire
      → résultat diarisation sur disque, validation et checkpoint par Python
      → libération des ressources et sortie
  → Python : attribution, segmentation et export
```

Les deux CLI actuels sont liés à la bibliothèque `parakeet`. Le premier jalon doit
vérifier les API disponibles dans le commit verrouillé, notamment la remise à zéro
des contextes, des callbacks et des caches entre les deux tâches.

Libérer un contexte ne garantit pas que toute la mémoire soit immédiatement rendue
au système : mesurer le pic RSS et les allocations conservées. Ne pas annoncer une
consommation bornée ou une amélioration mémoire sans mesure.

### Préparer une intégration future dans SonalPi/Electron

L’application autonome et un futur adaptateur SonalPi doivent pouvoir utiliser le
même cœur, sans dupliquer l’orchestration ni les algorithmes. La CLI sans interface
graphique doit couvrir **toute la chaîne** : conversion audio, inférence, validation,
reprise, attribution des locuteurs et restitution du résultat. Le moteur natif seul
ne remplace pas ce contrôleur.

```text
Interface Qt ────────────────────┐
                                ├→ cœur de traitement commun → moteur natif
SonalPi/Electron → CLI sans Qt ──┘
```

Contraintes à intégrer dès la conception :

- Le cœur et la CLI fonctionnent sans importer ni démarrer Qt.
- Une interface externe versionnée distingue progression, annulation, erreurs et
  résultat final ; elle ne se confond pas avec le protocole interne du moteur.
- Le résultat JSON versionné conserve mots, horodatages et locuteurs, indépendamment
  du format d’export choisi. Une intégration ne doit pas devoir analyser un SRT ou
  interpréter les journaux destinés aux humains.
- Les chemins du moteur, de FFmpeg, des modèles, du cache et du dossier de travail
  sont configurables, sans dépendance au répertoire courant ou à un emplacement
  propre à SonalPi. Les vérifications d’intégrité restent obligatoires.
- Les capacités et versions compatibles sont interrogeables par l’application hôte.
  Une dépendance absente ou incompatible produit une erreur exploitable sans dialogue.
- Une application hôte peut lancer, superviser et annuler le traitement comme un
  processus enfant ; sa fermeture ne doit pas laisser de calcul orphelin.

À terme, un composant autonome sans interface pourra fournir ce contrôleur et ses
dépendances, sans imposer l’installation de Python sur le poste. Son packaging,
le téléchargement des modèles et l’adaptateur SonalPi relèvent d’un chantier séparé.
SonalPi conservera la responsabilité du projet, de l’import, de la correction et du
codage qualitatif. Aucun format documentaire SonalPi n’est imposé à Transcrimoi.

### Répartition des responsabilités

| Élément | Responsabilité cible |
|---|---|
| Moteur natif | Inférence, ressources natives, sorties par phase et événements. |
| `transcrimoi/backend.py` | Contrat du moteur, capacités et construction de la commande unique. |
| `transcrimoi/process.py` | Supervision du processus, échanges de contrôle, journaux et arrêt. |
| `transcrimoi/progress.py` | Lecture bornée et validation des événements. |
| `transcrimoi/job.py` | Sélection des phases manquantes, validation, checkpoints et export. |
| `transcrimoi/gui.py` | Affichage et commandes utilisateur, sans inférence ni accès natif direct. |
| Préparation / packaging | Build reproductible, manifeste, notices et diagnostics. |

## 4. Contrat du moteur à figer avant l’implémentation

### Requête et capacités

- Une commande recevant un manifeste de traitement UTF-8 : version du protocole,
  identifiant d’exécution, chemins autorisés, paramètres et phases à calculer.
- Les chemins sont transmis sans shell, y compris avec espaces et caractères Unicode.
- Modes requis : ASR + diarisation, ASR seul et diarisation seule. Sans phase native
  manquante, Python ne lance pas le moteur.
- Une commande de diagnostic expose la version, le protocole et les capacités.
- Tout protocole inconnu ou demande incohérente échoue explicitement, avant calcul.
- Le contrôleur valide lui-même modèles, paramètres et provenance ; un événement
  envoyé par le moteur ne suffit jamais à rendre un résultat réutilisable.

### Sorties et événements

- Résultats ASR et diarisation dans des fichiers distincts, avec les schémas actuels.
- Écriture dans des fichiers temporaires, fermeture puis publication atomique.
- Journaux et événements lus sur disque, sans gros flux de sortie dans un pipe
  susceptible de bloquer le moteur.
- Événements versionnés : début de phase, progression, résultat disponible, fin ou
  erreur. Ils portent l’identifiant d’exécution et la phase, sans contenu transcrit.
- Distinguer « résultat disponible » et « étape validée » : seule Python valide le
  JSON, les horodatages et l’empreinte avant de mettre à jour `state.json`.
- Préserver les mesures réelles du [protocole de progression](progression-traitement.md)
  : encodage, décodage et durée effectivement analysée pour la diarisation.
- Borner la taille des messages, la lecture par tour et les événements en attente.
  Ignorer les événements tardifs d’une exécution terminée ou annulée.

### Frontière entre les phases

Le moteur ne doit pas obliger Python à attendre sa fin complète pour enregistrer
l’ASR. Prévoir un acquittement explicite :

1. Le moteur ferme et publie le résultat ASR, puis annonce sa disponibilité.
2. Python valide le résultat et enregistre son checkpoint atomiquement.
3. Python autorise le passage à la diarisation ; sinon il arrête le moteur.

Le jalon de conception fixe le transport de cet acquittement. Proposition : canal
stdin réservé à de petites commandes de contrôle versionnées, les sorties lourdes
restant sur disque. Prévoir détection de fermeture du contrôleur, délai maximal
d’attente et arrêt sur protocole invalide pour éviter un moteur orphelin ou bloqué.

Si le moteur échoue pendant la diarisation, le checkpoint ASR déjà validé reste
réutilisable. Un fichier `.part`, un simple événement de progression ou un résultat
non validé ne devient jamais un checkpoint.

### Erreurs et annulation

- Erreurs identifiant la phase, le code de sortie et le journal pertinent.
- Délais de réessai bornés pour les violations de partage Windows ; ne pas masquer
  l’erreur initiale par une erreur de nettoyage.
- Annulation disponible pendant chargement, calcul et attente d’acquittement.
- Arrêt coopératif si possible, puis arrêt forcé borné du processus si nécessaire.
- Aucun processus natif survivant à une annulation ou à la fermeture du contrôleur.
- Aucune poursuite de l’export après erreur, annulation ou résultat non validé.

## 5. Jalons de réalisation

### J1 — État de référence et contrat

**Audit et références Linux réalisés.** Voir le [relevé d’audit et d’essais](rapports/moteur-unifie-j1.md)
et le [contrat expérimental](contrat-moteur-unifie.md). Les essais du prototype et
du contrôleur figurent dans les rapports J2/J3 ; la qualification multiplateforme
reste à réaliser.

- [x] Figer un build de référence avec les deux moteurs actuels et leurs empreintes
  (copie locale Linux ; les références Windows/macOS restent à préparer).
- [x] Examiner les API ASR/VAD/diarisation du commit natif verrouillé.
- [x] Décrire précisément requête, événements, acquittements, capacités et erreurs
  du contrat interne, validé par le prototype et ses tests.
- [x] Spécifier et implémenter le [contrat CLI externe sans Qt](api-cli.md) : versions,
  progression, annulation, erreurs, résultat JSON et configuration des chemins ;
  le distinguer du protocole interne pour de futurs clients SonalPi/Electron.
- [x] Définir les règles de compatibilité des anciens dossiers de travail
  (pas de réutilisation automatique entre anciens CLI et moteur unifié).
- [x] Définir les jeux de tests et relever résultats, temps et mémoire de référence
  sous Linux : parole courte, silence long, parole longue et 34 segments ASR.
  Ces passes uniques ne constituent pas un benchmark statistique.

**Sortie attendue :** contrat testable et stratégie de migration explicite.

### J2 — Moteur commun autonome

**Prototype Linux réalisé.** Construction séparée via `scripts/build_unified_engine.py`,
client d’essai via `tests/tools/probe_unified_engine.py`. Voir le
[rapport J2](rapports/moteur-unifie-j2.md) pour les résultats et limites.

- [x] Ajouter une cible CMake `transcrimoi-engine`, liée directement à `parakeet`.
- [x] Réutiliser les fonctions natives de calcul des CLI, sans relancer leurs
  exécutables ni modifier les algorithmes ; conserver une comparaison de parité.
- [x] Implémenter les trois modes, les sorties par phase et les acquittements.
- [x] Encadrer la libération des ressources par RAII et réinitialiser le backend
  et les threads entre les phases ; premiers échantillons RSS sous Linux.
- [x] Tester le worker sans Qt ni pipeline produit, avec un client de protocole,
  y compris l’échec de diarisation après un résultat ASR acquitté.
- [ ] Qualifier la compilation et le cycle de vie sous Windows/macOS, l’annulation
  de bout en bout et les verrous persistants avant d’annoncer le moteur livrable.

**Sortie attendue :** un processus réalise les deux calculs et produit les résultats
attendus, sans lancer les anciens CLI. Conserver ces CLI comme référence de test.

### J3 — Intégration du contrôleur et reprise

**Cœur intégré sous Linux, sur choix explicite.** Voir le
[rapport J3](rapports/moteur-unifie-j3.md), les commandes et les limites. La fenêtre
et la CLI Python acceptent `--engine-build`, sans remplacer le backend par défaut.

- [x] Adapter `Backend`, la supervision et le lecteur d’événements.
- [x] Adapter `Job` pour superviser une session native commune tout en conservant
  deux validations et deux checkpoints indépendants.
- [x] Conserver le verrou de travail et les contrôles de provenance/empreintes.
- [x] Exposer le même cœur via la CLI Python sans Qt, sans logique spécifique à
  SonalPi ; vérifier sa chaîne complète depuis un processus parent de test.
- [x] Tester l’annulation, les erreurs, les résultats partiels et la reprise sous
  Linux, avec doubles explicites et vrais modèles.
- [x] Garder le contrat graphique et les exports ; aucun dialogue applicatif
  nécessaire entre transcription et diarisation. Essai Qt réel effectué.
- [x] Implémenter la CLI externe `api --protocol-version 1` : capacités, requête,
  résultat et erreurs versionnés, progression en direct, annulation JSON et EOF.
  [Essais Python/Node](rapports/api-cli-v1.md) réalisés sous Linux, avec modèles
  réels et simulations explicites. `--json-events` reste une autre interface.
- [ ] Qualifier l’API et ses canaux sur Windows/macOS avec le launcher autonome
  (jalons J4/J5). L’intégration au véritable projet SonalPi reste un chantier
  distinct, hors périmètre de cette branche.

**Sortie attendue :** un clic traite le média, et une reprise après échec de
diarisation ne recalcule pas l’ASR compatible déjà validé.

### J4 — Préparation et packaging

**Sources préparées, qualification CI en attente.** Voir les
[paquets expérimentaux](paquets-unifies.md) et le [rapport J4](rapports/moteur-unifie-j4.md).
Le build complet doit être effectué dans GitHub Actions, pas dans un second venv local.

- [x] Compiler séparément via `scripts/build_unified_engine.py`, après préparation
  du runtime de référence ; cible CMake et correctifs versionnés, sans dépendance
  à des modifications manuelles non suivies dans `vendor/`.
- [x] Versionner le manifeste/capacités, tracer le code natif et ses correctifs,
  mettre à jour les empreintes, et refuser les combinaisons incompatibles.
- [x] Ajouter un packaging expérimental dédié (`scripts/build_unified_desktop.py`,
  spec GUI + CLI), réutilisant les notices et outils communs du packaging existant.
  Ne pas modifier le chemin de release stable.
- [x] Préparer un paquet contenant le worker commun, FFmpeg et une seule copie
  des modèles ; aucun ancien CLI dans ce paquet.
- [x] Préparer les diagnostics GUI, CLI sans Qt et Node → API : deux phases,
  progression, annulation et réexport sans relancer le worker.
- [x] Configurer le workflow `Unified preview` sur les trois OS, sans droit de
  publication de release et avec rapports séparés des applications.
- [ ] Construire et tester effectivement les archives sur les trois OS dans Actions.
- [ ] Vérifier les versions embarquées, dépendances natives, signatures ad hoc
  macOS et Unicode sous Windows dans ces vrais paquets.

**Sortie attendue :** paquets autonomes traçables et diagnostics réussis sur les
trois OS, sans dépendance au dépôt ou à un Python installé sur le poste.

### J5 — Qualification Windows et distribution

- [ ] Tester sur machine propre, compte utilisateur standard et chemins Unicode.
- [ ] Observer le comportement avec Trend Micro Apex One et relever le nom exact
  des fichiers, règles et détections ; ne pas présumer un faux positif.
- [ ] Soumettre les détections jugées erronées à l’éditeur / administrateur.
- [ ] Étudier l’éligibilité, le coût et le stockage sécurisé des moyens de signature.
- [ ] Si la signature est disponible : signer les binaires finaux, horodater,
  recalculer les empreintes internes, tester puis créer l’archive et son SHA-256.
- [ ] Actualiser architecture, progression, préparation, tests et notes de version.

**Sortie attendue :** rapport de validation distinguant fonctionnement applicatif,
réputation/signature et politique antivirus. Aucune promesse de « zéro alerte ».

## 6. Matrice de validation

- Comparaison ancien/nouveau : silence, média court, média long, plus de 16 segments
  VAD, plusieurs locuteurs et chevauchements ; contrôles des JSON et des neuf exports.
- Processus : un seul démarrage du moteur pour ASR + diarisation, un pour une phase
  manquante, zéro si tout est réutilisable ; FFmpeg compté séparément.
- Mémoire : pic RSS, transition ASR → diarisation et libération des ressources.
- Reprise : succès ASR puis crash/annulation de diarisation, checkpoint corrompu,
  provenance différente, fichiers temporaires et résultat final déjà existant.
- Protocole : lignes fragmentées, inconnues, trop longues ou invalides, événements
  tardifs, absence d’acquittement et fermeture du contrôleur.
- Intégration future : chaîne complète sans Qt, pilotage depuis un processus parent,
  résultat JSON versionné, chemins configurables et absence de dialogue ; refus
  explicite des versions incompatibles. Aucun SonalPi installé n’est requis pour
  ces tests de contrat.
- Windows : verrouillage temporaire et persistant des sorties, nettoyage bloqué,
  antivirus empêchant un lancement, diagnostic initial préservé.
- Interface : progression cohérente, annulation réactive, erreurs lisibles et aucun
  dialogue applicatif nécessaire entre les phases.
- CI : tests simulés sans modèles, tests natifs et diagnostics des paquets sur
  Windows, Linux et macOS ; corpus privés jamais publiés dans les artefacts.

## 7. Migration et retour arrière

Développer et qualifier sur cette branche sans remplacer une release pendant les
premiers jalons. Conserver la voie actuelle comme référence comparative, pas comme
repli automatique silencieux : un échec du moteur unifié doit rester visible.

Une modification de provenance peut rendre les anciens checkpoints incompatibles.
Par défaut, ne pas les réutiliser ; une éventuelle migration exige des règles et des
tests explicites. Ne pas supprimer les anciens dossiers de travail de l’utilisateur.

La première diffusion doit être une préversion identifiable, avec commit, protocole,
empreintes et rapports de tests traçables. Garder les paquets précédents accessibles
pour revenir à une version connue. La publication publique nécessite une décision
explicite après validation ; ce plan n’autorise pas à remplacer la release actuelle.
