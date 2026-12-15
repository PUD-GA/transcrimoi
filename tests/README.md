# Tests et expériences

Tout le matériel de validation est regroupé ici, **séparé de l’application**.
Les rapports synthétiques et contrats sont conservés dans `docs/`.

```text
tests/
  test_*.py       Tests automatisés ; doubles d’inférence explicitement nommés
  paths.py        Emplacements communs, indépendants du répertoire courant
  tools/          Outils de validation et d’expérimentation
  fixtures/       Petites références JSON partageables (pas les transcriptions)
  experiments/    Paramètres et modèles figés des expériences
  sources/        Corpus locaux confidentiels ; seul README.md est versionné
  models/         Modèles expérimentaux locaux ; seul README.md est versionné
  runs/           Résultats et checkpoints locaux ; seul README.md est versionné
```

Exécuter les commandes depuis la racine du projet, avec le Python de l’environnement
du projet : `.venv/bin/python` sous Linux/macOS, ou
`.\.venv\Scripts\python.exe` sous Windows.

## Tests automatisés, sans modèles

```bash
python -m unittest discover -s tests -v
```

Les tests du noyau ne nécessitent pas Qt. Les tests de fenêtre nécessitent l’extra
`.[gui]` et FFmpeg ; ils simulent l’inférence, mais utilisent de vrais threads,
processus et FFmpeg. Les cas du corpus privé sont ignorés s’il n’est pas présent.
Sous Linux sans affichage, définir `QT_QPA_PLATFORM=offscreen`.

La suite vérifie aussi les frontières de l’architecture, les règles `.gitignore`,
la non-publication de fichiers privés déjà indexés et les chemins des expériences.
Un corpus vide ne peut pas être figé comme une nouvelle référence par erreur.
Les tests de vérification des modèles utilisent de petits fichiers factices : cache
persistant, invalidation après changement, corruption, vérification forcée, cache
inaccessible et téléchargement vérifié avant mise en cache.

Les outils peuvent être lancés directement comme ci-dessus ou comme modules,
par exemple `python -m tests.tools.check_repository`.

## Formats de sortie

`tests/test_exports.py` contrôle les neuf rendus, les colonnes tabulées, les temps, le
texte Unicode, WebVTT, les locuteurs inconnus, les résultats vides et les protections
de fichiers. Les tests Job/Qt vérifient aussi le changement de format sans relancer
la conversion ou les calculs natifs ; la CLI réexporte un JSON sans backend ni modèles.
Voir les [conventions et commandes d’export](../docs/formats-export.md).
Les exports locaux TXT/TSV sont ignorés par Git, à l’exception des noms de code/licence
explicitement autorisés (`requirements*.txt`, `LICENSE*.txt`, `LICENCE*.txt`, `CMakeLists.txt`).

## Moteur unifié expérimental

`tests/test_engine_protocol.py` valide le protocole et ses lignes fragmentées sans
modèle ni Qt. `tests/test_build_unified_engine.py` simule les outils de build pour
vérifier les garde-fous et le manifeste ; ce ne sont pas des essais de compilation.

Après compilation explicite via `python scripts/build_unified_engine.py`, définir
`TRANSCRIMOI_TEST_ENGINE` avec le chemin absolu du binaire pour activer les tests
natifs de requête/contrôle de `tests/test_native_engine.py`. Ajouter
`TRANSCRIMOI_TEST_ENGINE_MODELS=1` pour les essais avec les vrais modèles verrouillés.
Sans ces variables, les tests natifs optionnels sont ignorés.

`tests/tools/probe_unified_engine.py` compare les anciens CLI et le moteur commun
sur un WAV, avec validation avant ACK et comparaison des neuf exports. C’est un
outil de validation distinct du contrôleur produit. Consulter le
[bilan de parité et ses limites](../docs/rapports/moteur-unifie.md).
Les résultats restent sous `tests/runs/`, sans diffusion automatique.

`tests/test_unified_backend.py` et `tests/test_unified_job.py` couvrent l’intégrité,
la sélection explicite, les vrais checkpoints, les acquittements et l’annulation
avec un worker d’inférence explicitement simulé. Les tests de fenêtre couvrent le
même chemin avec de vrais threads Qt. `NativeEngineJobTests`, dans les tests natifs
opt-in, utilise le véritable `Job` et les modèles réels : comparaison aux anciens
CLI, reprise après panne/annulation et CLI complète avec imports Qt interdits.
Voir les [règles d’orchestration et de reprise](../docs/architecture.md).

## API CLI et client Node

`tests/test_api_protocol.py` vérifie requêtes, contrôle, encodages et limites des
canaux sans modèles. `tests/test_api.py` lance la vraie API et FFmpeg avec un backend
explicitement simulé : progression en direct, annulation/reprise, déconnexion,
backpressure et disparition de l’hôte. `tests/test_node_api_client.py` utilise
l’adaptateur Node d’exemple, avec contrôle du résultat et de son SHA-256.

Avec les variables natives ci-dessus, `NativeEngineJobTests` vérifie également
l’API et l’exemple Node contre le vrai moteur et ses modèles, sans Qt. Les essais
Node nécessitent Node 18+ ; ils sont ignorés si Node n’est pas disponible.
Voir le [contrat API](../docs/api-cli.md) et les [résultats](../docs/rapports/api-cli-v1.md).
Aucun de ces tests ne publie de release ni n’installe un module dans SonalPi.

## Tester une préversion autonome

`tests/test_desktop_package.py` vérifie sans poids réels ni PyInstaller les emplacements
source/gelés, l’absence de cache dans le bundle, la sélection des seuls modèles déclarés,
les empreintes finales et les archives. Le diagnostic embarqué `--self-test` ouvre Qt et
traite du silence avec le vrai runtime ; il est lancé automatiquement avant l’archivage.

Le workflow manuel **Desktop CPU** avec `native=true` valide le moteur ; `package=true`
ajoute les builds autonomes et implique `native`. Les petits artefacts `test-report-OS`
ne sont jamais des applications. Les vrais paquets se trouvent dans `transcrimoi-preview-OS`.
Voir les [instructions des préversions](../docs/paquets-autonomes.md).

### Paquet unifié expérimental

Le workflow **Unified preview** compile, teste et prépare des artefacts GUI + CLI/API
sur Windows x86-64, Linux x86-64 et macOS ARM64, sans tag ni publication de release.
Le packaging utilise le Python 3.12 du runner ; un seul `.venv` local suffit.
Les [instructions](../docs/paquets-unifies.md) distinguent applications et rapports CI.

`tests/test_unified_package.py` vérifie le staging, les empreintes après packaging,
les deux launchers et le cloisonnement des ressources. Les diagnostics gelés dans
Actions exercent GUI, CLI sans Qt et client Node avec progression, annulation et
réexport sans worker supplémentaire. Leur [état par plateforme](../docs/rapports/moteur-unifie.md)
distingue les exécutions réussies des essais encore à effectuer.

Pour activer les tests natifs depuis le manifeste, sans supposer un dossier `Release`
spécifique au compilateur :

```bash
TRANSCRIMOI_TEST_ENGINE_MODELS=1 python tests/tools/run_unit_tests.py \
  --engine-build build/unified-engine/engine-build.json
```

### Installateur Windows expérimental

`tests/test_windows_installer.py` vérifie sans exécuter d’installateur les garde-fous,
la sélection du paquet déjà testé, les empreintes, les paramètres Inno Setup et
l’interdiction d’effacer une installation personnelle pendant le diagnostic.

Après compilation sur le runner Windows, `scripts/check_windows_installer.py`
exerce réellement installation par utilisateur, registre des applications installées,
raccourcis, GUI/CLI/API installées et désinstallation en préservant les données.
Ces tests réels ne sont pas exécutables sous Linux. Les diagnostics sont séparés
du fichier Setup ; voir les [instructions Windows](../docs/paquets-unifies.md#installer-sous-windows).

## Vérifier les fichiers avant GitHub

```bash
python tests/tools/check_repository.py --list
```

Sans `.git`, un dépôt temporaire est utilisé **sans modifier le projet**. Avec un dépôt,
les fichiers indexés et les fichiers non ignorés sont examinés. Un fichier indexé malgré
`.gitignore`, un lien symbolique ou un fichier de plus de 5 Mio fait échouer le contrôle.
Un `.gitignore` n’efface pas un secret déjà commité : il faut alors traiter l’historique
et révoquer les identifiants concernés. Cet outil n’analyse pas le contenu à la recherche
de tous les secrets possibles ; relire les fichiers avant publication.

Les sources et résultats ne doivent jamais être ajoutés avec `git add -f`.
Le `MANIFEST.in` exclut également ces données des archives source Python ; les roues
Python ne contiennent que l’application.

## Corpus de référence SonalPi2

Emplacements locaux :

- `tests/sources/synth/audio/` : quatre MP3 fournis ;
- `tests/sources/synth/srt/` : leurs quatre SRT de référence ;
- `tests/sources/reel/` : entretien réel fourni, sans référence humaine figée ;
- `tests/sources/wamatipsia/` : WAV WamaTipsIA et coupes du diagnostic.

Les médias et les transcriptions ne sont pas dans Git. Seul l’inventaire avec
empreintes et caractéristiques est partageable : `tests/fixtures/corpus_manifest.json`.

```bash
python tests/tools/check_corpus.py
```

FFprobe est nécessaire. `--write-manifest` remplace explicitement l’inventaire : ne
l’utiliser qu’après avoir décidé de changer la référence, jamais automatiquement en CI.
Les chemins de l’inventaire sont relatifs à la racine du projet et utilisent `/`, y
compris sous Windows.

## Essai réel du corpus synthétique

Après préparation du backend et de ses trois modèles :

```bash
python tests/tools/run_corpus.py --threads 4 --output-dir tests/runs/synth-fluid-nouveau
```

`--case 4Etudiants` limite l’essai à un fichier. Les sorties sont dans `srt/`, les
checkpoints dans `work/`, et le rapport dans `report.json` du dossier choisi.
Les destinations existantes ne sont pas écrasées sans `--overwrite` explicite.
Les WER indicatifs comparent aux SRT synthétiques fournis, **pas à des annotations
humaines de validation**. Ils ne qualifient pas la précision sur entretiens réels.

Tests natifs ciblés, après compilation :

```bash
ctest --test-dir build/native -C Release -R '^(test_sas_merge|test_vad_segmenter|cli_version_long)$' --output-on-failure
```

## Essai bout-en-bout de la fenêtre avec le modèle réel du produit

```bash
python tests/tools/smoke_gui.py --output-dir tests/runs/gui-silence-nouveau
python tests/tools/smoke_gui.py --source chemin/entretien.wav --output-dir tests/runs/gui-parole-nouveau
```

Chaque dossier doit être **nouveau**. Sans source : trois secondes de silence, avec
zéro bloc attendu. Avec une source parlée : au moins un bloc attendu. Le test produit
un SRT, des captures et un rapport JSON. `--preview-only` capture la fenêtre sans modèle.
Sous Windows, utiliser le plugin Qt natif pour contrôler le rendu des polices.
Voir les [résultats de l’interface](../docs/rapports/validation-interface.md).

## Expérience historique v3 / Ultra

Configuration : `tests/experiments/ultra-f16.lock.json`. Elle fige le runtime, le modèle
Ultra et son témoin v3, les quatre coupes et les facteurs de padding.

```bash
python tests/tools/compare_ultra.py --download-model --output-dir tests/runs/wamatipsia/comparaison-nouvelle
```

Le téléchargement place **v3 et Ultra dans `tests/models/`**, indépendamment du modèle
Fluid du produit. Il ne change pas `backend.lock.json` ni les anciens SRT.
Les coupes utilisent le même PCM et zéro ou 250 ms de silence de chaque côté, sans
seconde VAD, dictionnaire, forçage de langue ou LLM. Les temps incluent le chargement
natif ; ce ne sont pas des benchmarks isolés ni une mesure de qualité humaine.

Les anciens rapports et extraits restent sous `tests/runs/wamatipsia/`. Le WAV source
est dans `tests/sources/wamatipsia/WamaTipsIA.wav`, avec l’empreinte d’origine conservée.
Voir le [rapport Ultra](../docs/rapports/essai-ultra-gguf.md) et le [diagnostic Murmure](../docs/rapports/diagnostic-murmure.md).

## Expérience Ultra F16 / Fluid Speech Pro Q8

Configuration figée : `tests/experiments/fluid-q8.lock.json` (révisions, tailles,
SHA-256 des modèles, inventaire du corpus et coupes WamaTipsIA).
Depuis l’adoption de Fluid, Ultra est conservé dans `tests/models/` ; Fluid est partagé
avec le produit dans `models/` lorsqu’il est présent, sinon téléchargé dans `tests/models/`.
L’expérience ne change pas le backend du produit, les anciens checkpoints ou les anciens SRT.
Le [compte rendu du premier essai](../docs/rapports/essai-fluid-speech-pro.md) conserve ses résultats
historiques et distingue la recommandation initiale de la décision utilisateur ultérieure.

```bash
python tests/tools/compare_fluid.py --download-model --suite smoke --output-dir tests/runs/fluid-smoke-nouveau
python tests/tools/compare_fluid.py --suite all --output-dir tests/runs/fluid-comparison-nouvelle
```

`smoke` vérifie les 30 premières secondes du premier média synthétique avec les deux
modèles. `all` compare les quatre médias synthétiques complets et les quatre extraits
WamaTipsIA, sans padding. `corpus` et `wamatipsia` permettent de les exécuter séparément.
Chaque dossier de sortie doit être nouveau ; les corpus locaux sont nécessaires.

Les deux modèles utilisent le même pipeline CPU, quatre threads ASR, Silero, Nemotron
et les mêmes règles d’attribution/segmentation. Les rapports locaux conservent les
empreintes, les résultats JSON/SRT, les journaux, le texte des extraits et les temps.
Sous Linux, GNU time mesure aussi le pic RSS du processus ASR seul ; ailleurs cette
mesure reste `null`. Aucun mode « clean » n’est activé.

Le WER porte sur les SRT synthétiques fournis, pas une référence humaine indépendante.
Les extraits WamaTipsIA n’ont pas de WER faute de référence. La validation des
horodatages est structurelle, pas une mesure de leur justesse. Une exécution par
condition, Ultra toujours en premier : pas un benchmark statistique. La comparaison
change à la fois le modèle et sa précision (Ultra F16 / Fluid Q8_0).
Depuis la version 0.2.0, les deux modèles passent par le même filtrage ciblé de `<unk>`.
Les nouveaux rapports enregistrent version, politique de filtrage, nombre de mots natifs
et nombre d’omissions ; leurs scores SRT ne sont pas directement ceux du premier essai,
antérieur à ce filtrage. Les JSON natifs restent intacts.

## Photon : archive expérimentale, pas dépendance produit

Le test Photon CPU est documenté dans [son compte rendu](../docs/rapports/essai-photon-cpu.md).
Les anciens environnements expérimentaux et caches SDK locaux ne sont ni supprimés ni distribués.
Les fichiers de téléchargement expérimentaux locaux sont dans `tests/models/photon-ultra-f16/` ;
le fichier `.part` qu’ils contiennent n’est pas un modèle complet exploitable.

Si l’expérience doit être répétée, utiliser un environnement **distinct et propre**,
installer Torch CPU puis `moondream==2.6.1` uniquement dans cet environnement. Ne pas
figer ses dépendances dans celles de l’application. L’extrait de référence est conservé
sous `tests/runs/wamatipsia/diagnostic-murmure/first-cut-exact.wav`.

## Structure et archives

Les chemins actuels sont ceux présentés en tête de ce guide. La migration initiale
et ses contrôles sont conservés dans le [rapport de rangement](../docs/rapports/rangement-depot.md).
Ne pas réécrire les anciennes provenances pour simuler une reprise compatible :
un média déplacé ou une version de moteur différente demande une nouvelle tâche.

Le workflow CI est dans `.github/workflows/desktop.yml`. Il utilise seulement des données
synthétiques créées à l’exécution, sauf déclenchement explicite des essais natifs avec modèles.
Aucun entretien utilisateur ne doit être publié comme artefact CI.
La [validation native Fluid sur les trois OS](https://github.com/PUD-GA/transcrimoi/actions/runs/43644971974)
a réussi (compilation, CTest et silence depuis la fenêtre) ; elle ne remplace pas les
qualifications humaines et sur machines propres.
