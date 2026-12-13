# J4 — Structure et préparation des paquets unifiés

## Statut avant commit

Branche `feature/moteur-natif-unifie`. Sources de packaging et workflow préparés ;
**aucun paquet gelé J4 n’est encore qualifié sur les trois systèmes**. La release
publique 0.5.0, les tags et les workflows de publication existants ne sont pas modifiés.

Le commit J1–J3/API `76366a3` existe déjà localement. Le présent audit porte sur
les changements J4 suivants, avant leur nouveau commit ; aucun push de ce travail
n’a été effectué à ce stade.

## Organisation contrôlée

- `transcrimoi/` : produit, contrôleur, API et diagnostics embarqués ; aucun import
  des tests ou des scripts développeur. La CLI/API reste indépendante de Qt.
- `scripts/native/engine/` : seul worker commun, sources et CMake versionnés.
- `scripts/build_unified_desktop.py` et `transcrimoi_unified.spec` : packaging
  expérimental distinct du chemin stable ; GUI et launcher console partagent
  un runtime et une seule copie des trois modèles.
- `scripts/check_unified_package.py` : contrôle développeur du paquet extrait,
  sans dépendance circulaire avec le constructeur de paquet.
- `tests/` : doubles explicites, tests unitaires et tests natifs opt-in ; client
  Node de qualification séparé du produit.
- `examples/` : adaptateur Node/Electron, sans dépendance Electron imposée.
- `docs/` et `docs/rapports/` : contrats courants et résultats d’essais séparés.
- `.venv/` : seul environnement local conservé. Le second environnement créé
  pour le packaging a été supprimé, ainsi que les builds J4 locaux incomplets.
- `build/`, `dist/`, `vendor/`, `models/`, corpus et résultats locaux : ignorés
  par Git et exclus de la distribution source.

## Packaging et CI préparés

Le workflow `Unified preview` utilise le Python 3.12 du runner et Node 22 sur
Linux x86-64, Windows x86-64 et macOS ARM64. Il vérifie la plateforme, compile
le runtime de référence puis le worker commun, active les tests natifs depuis
le manifeste vérifié, et construit le paquet expérimental.

L’archive est extraite dans un chemin Unicode. Les diagnostics sont exécutés
avec un cwd temporaire hors du dépôt et sans Python/FFmpeg hôte dans PATH :
GUI, CLI sans Qt et Node → API, progression, annulation et réexport sans worker.
Les capacités du launcher fournissent les chemins embarqués via `runtime_defaults`.

Sous macOS, le manifeste prévoit les liens Resources/Frameworks sans autoriser
une sortie arbitraire du répertoire d’un manifeste externe. Le worker est empreinté
après les transformations PyInstaller, puis le bundle reçoit sa signature ad hoc.
Sous Windows, le worker utilise l’ouverture WAV Unicode de dr_wav pour le WAV
mono 16 kHz validé par le contrôleur, sans modifier les CLI de référence.
Ces chemins spécifiques nécessitent encore la qualification réelle dans Actions.

Les applications et diagnostics sont dans des artefacts séparés. Le workflow
n’a que `contents: read` et ne contient aucune création de tag/release. Le ZIP
Actions Windows contient directement les fichiers de l’application, sans second
ZIP à ouvrir ; Linux/macOS conservent leurs archives internes et empreintes.

## Validation locale

Avec le `.venv` existant, le worker et les modèles verrouillés déjà disponibles :

```bash
QT_QPA_PLATFORM=offscreen TRANSCRIMOI_TEST_ENGINE_MODELS=1 \
  .venv/bin/python tests/tools/run_unit_tests.py \
  --engine-build build/unified-engine/engine-build.json
```

**348 tests, 2 ignorés, aucun échec.** Les deux ignorés nécessitent un corpus
utilisateur non distribué. Les tests incluent de vraies inférences Linux, les
comparaisons à l’ancien backend, les neuf exports, l’API et le client Node.
Les nouveaux tests de packaging utilisent des fixtures factices clairement
identifiées : ils ne constituent pas une validation du paquet gelé.

Contrôles complémentaires :

- 139 fichiers publiables, aucune anomalie dans l’audit Git et `.gitignore` ;
- archive source construite et contrôlée : nouveaux scripts, sources natives,
  client Node et workflow présents ; modèles, binaires et données privées absents ;
- trois tests CTest du runtime de référence réussis ;
- YAML du workflow analysé : matrice trois plateformes, branche expérimentale,
  permissions en lecture seule ; syntaxe Node vérifiée ;
- liens de documentation vérifiés par la suite de tests ;
- recherche de formats usuels de secrets sans signal (non exhaustive), et diff
  sans erreur de whitespace ;
- correction du rehash macOS pour écrire la cible Resources, sans remplacer le
  lien Frameworks par un fichier : couvert par le test de disposition BUNDLE.

Le premier environnement Python local n’a pas la bibliothèque partagée nécessaire
à PyInstaller. Les essais locaux de packaging ont été interrompus ; la décision
est de réserver ces builds à GitHub Actions, sans maintenir un second venv local.

## Limites et suite

Avant toute diffusion : exécuter le workflow sur la branche, examiner les trois
builds, corriger leurs éventuels échecs et effectuer des essais sur postes propres.
La signature d’éditeur, la notarisation et le comportement avec Apex One restent
à qualifier. Aucune promesse de suppression des alertes antivirus.

## Suivi du premier build CI (`23d6586`)

[Exécution Unified preview](https://github.com/PUD-GA/transcrimoi/actions/runs/49139343502) :

- **Linux réussi**, y compris la compilation native, les tests avec modèles et
  le diagnostic GUI + CLI/API du paquet extrait ; artefact expérimental produit.
- **Windows : 7 assertions en échec**, avant compilation native : noms temporaires
  courts `RUNNER~1` comparés aux chemins canoniques `runneradmin`.
- **macOS : 8 assertions en échec**, au même stade : `/var/...` comparé à
  `/private/var/...`. Les autres échecs de cette exécution sont les mêmes comparaisons
  de chemins, pas des erreurs de compilation du moteur.

Correctif : comparer les chemins attendus avec `.resolve()` lorsque le produit
renvoie volontairement un chemin canonique. Les contrôles de confinement, les
empreintes, les algorithmes et le code produit restent inchangés.

Régression supplémentaire : backend chargé via un alias de dossier, chemins de
requête et de modèles canoniques, et rejet maintenu d’un lien vers un moteur
réellement extérieur au build. Un essai complet avec `TMPDIR` pointant sur un lien
symbolique reproduit le décalage d’alias sous Linux : **349 tests, 2 ignorés, aucun
échec**, avec le vrai worker et les modèles déjà présents. Cet essai a aussi permis
de corriger une attente analogue dans le test du lanceur `.desktop` Linux.

La prochaine exécution Actions doit encore qualifier les compilations et paquets
Windows/macOS ; la réussite de la simulation locale ne les remplace pas.

## Suivi du second build CI (`90cab2d`)

[Exécution Unified preview](https://github.com/PUD-GA/transcrimoi/actions/runs/49141343718) :
Linux et macOS ARM64 réussissent, paquets et diagnostics GUI + CLI/API compris.
Windows passe les tests natifs et construit le paquet, mais échoue pendant le
diagnostic GUI de l’archive extraite dans `extracted été`.

Le rapport embarqué confirme que Qt et l’icône fonctionnent. L’erreur vient du
chargeur Silero : l’en-tête GGUF est lu, puis `std::ifstream(path, ...)` ne peut pas
rouvrir les poids depuis ce chemin UTF-8 contenant un accent sous Windows.

Le correctif versionné `0003-silero-utf8-weights-path.patch` utilise
`std::filesystem::u8path` pour cette réouverture, conformément au chemin UTF-8 déjà
employé pour l’en-tête. Aucun poids, paramètre ni calcul d’inférence n’est changé.
Les empreintes du build natif et du worker final sont recalculées normalement.

Une régression native charge réellement le VAD depuis un dossier et un nom de
modèle Unicode (accents et caractère hors BMP), en ne copiant que le petit modèle
VAD. Le diagnostic de packaging expose aussi l’erreur du rapport enfant dans les
logs Actions, plutôt que le seul code de sortie générique.

Après recompilation du worker sous Linux : **351 tests, 2 ignorés, aucun échec**,
avec modèles réels et dossier temporaire aliasé. Le correctif reste à confirmer
sur le vrai paquet Windows dans la prochaine exécution CI.
