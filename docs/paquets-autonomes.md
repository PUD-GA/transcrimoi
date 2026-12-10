# Préversions autonomes de transcrimoi

**Paquets de validation, pas des releases qualifiées.** Ils ne sont ni signés avec une
identité éditeur, ni notariés sur macOS. Leur installation sur machines propres reste
à qualifier. Le code original de transcrimoi est sous Apache 2.0 ; les composants tiers
conservent leurs licences. L’inventaire des notices ne remplace pas l’audit de
redistribution des bibliothèques, de Qt et du build FFmpeg.
Ne pas annoncer ces préversions comme des installateurs prêts à distribuer.

## Première validation des paquets

Le [build manuel avec packaging](https://github.com/PUD-GA/transcrimoi/actions/runs/43646231299)
a réussi sur les trois OS. Les rapports du binaire gelé confirment Qt, FFmpeg et Fluid
sur trois secondes de silence (zéro bloc) : macOS arm64, Windows AMD64 et Linux x86-64.
Les artefacts historiques `transcrimoi-preview-*` pesaient environ 1,09 Go (macOS),
1,12 Go (Windows) et 1,19 Go (Linux), modèles inclus. Ce build précédait les changements
actuels ; il ne valide pas à lui seul la prochaine release.

Le paquet Linux local a également été extrait hors du dépôt et testé avec un `PATH`
vide et sans environnement Python actif. Aucun cache n’est écrit dans ses ressources.
Ces vérifications ne sont **pas** des essais sur machines propres, une qualification de
la parole réelle dans les paquets, ni une autorisation de redistribution publique.

## Releases : téléchargement direct des archives finales

Pousser un tag `v<version>` construit et publie une **Release de préversion**, uniquement
après réussite du build et des diagnostics sur les trois OS. L’option manuelle `release`
conserve un **brouillon** à vérifier et publier manuellement. Les pièces jointes (Assets)
sont les archives finales : ZIP Windows compressé, `.app.zip` macOS créé avec `ditto`
pour préserver liens et permissions, et `.tar.gz` Linux. **Une seule extraction est
nécessaire sur chaque plateforme.** Ne pas télécharger les archives « Source code ».

Les tailles et SHA-256 sont joints séparément ; les rapports de diagnostic restent
internes aux artefacts Actions. Le job de Release vérifie les trois archives, leurs
empreintes et leurs diagnostics avant tout envoi. Le tag est `v<version>`
(par exemple `v0.5.0`), sur le commit testé. Le tag poussé est accepté uniquement s’il
correspond à ce commit ; aucun tag ni aucune Release n’est déplacé ou écrasé.
Les anciens tags `preview-v…-<exécution>-<tentative>` sont conservés comme historique.
Les pièces jointes de Release n’expirent pas après sept jours.

En mode manuel, le brouillon permet une vérification avant publication depuis **Releases**.
En mode tag, les six fichiers publics sont d’abord téléversés dans un brouillon ; celui-ci est
rendu public uniquement après réussite complète. Cela ne résout ni les réserves de licence,
ni la signature/notarisation, ni la qualification. Suivre la
[procédure de release](release.md), en particulier l’audit des composants tiers et les
vérifications qui doivent précéder la publication.

### Réparation exceptionnelle du paquet Windows

Le workflow manuel `repair-windows-release.yml` reconstruit Windows depuis le commit
sélectionné, exécute les tests et le diagnostic autonome, puis remplace uniquement le
ZIP Windows et son empreinte sur la release existante. Il ne déplace pas le tag et ne
modifie pas les archives Linux/macOS. Le commit du correctif est ajouté aux notes.
Les rapports `self-test` sont retirés des pièces jointes publiques et conservés dans
Actions. Ce remplacement est réservé aux corrections explicitement autorisées ; la
publication normale continue de refuser l’écrasement d’une release existante.

## Artefacts Actions : secours et rapports

- `test-report-OS` : captures, rapports JSON et journaux ; quelques dizaines de Ko.
  Ce n’est **pas une application**.
- `transcrimoi-preview-OS` : application autonome avec Python, Qt, FFmpeg, les deux
  exécutables natifs et les trois modèles du produit (environ 1,14 Go de poids seuls).
  Sous Windows, le contenu de l’application est envoyé directement dans l’artefact :
  le ZIP téléchargé ne contient donc plus un second ZIP. Linux conserve un `.tar.gz`
  pour les permissions et macOS un `.app.zip` pour la structure du bundle. Aucune
  dépendance Torch/Photon ni besoin de Python, compilateur, réseau ou FFmpeg
  préinstallés pour l’utiliser. Les bibliothèques système de l’OS restent nécessaires.

Ces artefacts Actions restent sept jours. Leur enveloppe ZIP supplémentaire sur Linux
et macOS subsiste comme solution de secours ; pour une seule extraction, choisir les
pièces jointes de la Release. Ne pas confondre un rapport de tests avec l’application.

## Lancer les validations

GitHub → Actions → **Desktop CPU** → **Run workflow**, branche `main` :

1. `native=true`, `package=false` : compiler et tester les vrais modèles sur les trois OS.
2. `package=true` : implique la validation native, puis construit, teste et archive
   l’application autonome sur chaque OS. Les poids sont téléchargés une fois par job.
3. `release=true` : implique `package` et `native`, puis crée une Release en brouillon
   avec les archives finales des trois OS. Vérifier ses pièces jointes et ses notes dans
   **Releases**, puis publier manuellement la préversion si sa diffusion est autorisée.
   Le jeton GitHub reçoit le droit d’écriture uniquement dans le job de Release.

Un push de branche ou une pull request ne lance que les tests simulés et la capture,
sans modèles ni packaging. Un push de tag `v<version>` lance la construction et la
publication de la préversion. Un paquet n’est archivé qu’après réussite du diagnostic
du binaire gelé.

## Ouvrir une préversion

Ouvrir le paquet correspondant à la plateforme :

- **Windows x86-64** : extraire une seule fois le ZIP de la Release, ouvrir le dossier
  `transcrimoi`, puis lancer `Transcrimoi.exe`. Conserver `_internal/` à côté du programme.
- **macOS Apple Silicon** : extraire une seule fois le `.app.zip` de la Release avec
  l’Utilitaire d’archive de macOS, en préservant les liens symboliques,
  puis ouvrir `transcrimoi.app`. Finder peut refuser cette application non notariée ;
  pour un essai de confiance, utiliser la procédure d’autorisation manuelle de macOS.
  Aucune désactivation globale de Gatekeeper n’est nécessaire ni recommandée.
  Cette matrice ne produit pas de paquet Mac Intel.
- **Linux x86-64** : extraire une seule fois le `.tar.gz` de la Release en conservant les permissions et les liens,
  lancer `transcrimoi/transcrimoi`. Le paquet CI est construit sur Ubuntu 22.04 ; la
  compatibilité avec d’autres distributions, glibc, affichages et CPU reste à tester.

Si vous téléchargez les artefacts Actions de secours plutôt qu’une Release, extraire
d’abord le ZIP ajouté par GitHub sur Linux/macOS ; Windows reste à une extraction.

Ne pas déplacer un exécutable seul hors de son dossier. Les paquets utilisent le
runtime embarqué, pas le dépôt source. Leurs checkpoints et journaux vont dans les
données locales de l’utilisateur. Les caches de vérification des modèles vont dans
le cache utilisateur, **jamais dans le bundle**, pour préserver ses ressources/signatures
et permettre l’exécution depuis un dossier non inscriptible.

Pour rejouer le diagnostic embarqué, fournir un dossier de sortie **nouveau** :

```text
transcrimoi --self-test chemin/nouveau-diagnostic
```

Sur macOS, l’exécutable est `transcrimoi.app/Contents/MacOS/transcrimoi`.
Le diagnostic ouvre/capture Qt, traite trois secondes de silence avec FFmpeg et les
vrais modèles, et exige zéro bloc. Les rapports et captures n’utilisent aucun média
utilisateur. Il ne prouve pas la qualité d’une transcription parlée, ni l’ensemble des
interactions de la fenêtre ou le fonctionnement sur une machine propre.

## Construire localement

Préparer d’abord le moteur et les modèles, puis utiliser un environnement propre :

```bash
python -m pip install -e '.[gui,package]'
python scripts/prepare_backend.py --download-models --jobs 3
python scripts/build_desktop.py
```

Sous Windows, employer `".[gui,package]"`. Le build demande les outils habituels
Git/CMake/C++ et FFmpeg. `--ffmpeg` permet de désigner le vrai exécutable, pas un shim.
`--work-dir` et `--output-dir` permettent de choisir de nouveaux dossiers pour rejouer
sans écraser un paquet précédent. Résultats par défaut : `dist/desktop/` ; travail et
rapport de diagnostic : `build/desktop/`.

PyInstaller collecte uniquement l’application, le runtime et les notices sélectionnés.
Ni corpus, ni résultats privés, ni modèles expérimentaux, ni environnements de
développement ne sont ajoutés. Les empreintes des exécutables natifs sont recalculées
après les éventuelles modifications de chargement/signatures de PyInstaller.
L’archive est construite après le diagnostic ; sa taille et son SHA-256 sont enregistrés.

## Notices et distribution restante

Les préversions contiennent un dossier `notices/` : licence Apache 2.0 du projet
(`transcrimoi-LICENSE`), notices du projet et du correctif natif (`transcrimoi-NOTICE`),
attributions des modèles, licences figées des modèles et du runtime, licences disponibles de Qt/Python,
configuration et licence annoncées par FFmpeg. Les licences de dépendances système
collectées automatiquement ne sont pas garanties exhaustives. Les versions du build
et les références des poids sont conservées avec le runtime.

Avant publication : compléter les notices et les obligations de
source/reconstruction/remplacement des composants tiers, auditer FFmpeg
et ses codecs/bibliothèques. Pour une distribution stable qualifiée, il reste aussi
à signer les paquets, notarier macOS, qualifier les CPU et les machines propres,
puis fabriquer les installateurs Windows/macOS/Linux. Voir la
[procédure de release](release.md) et les [composants tiers](composants-tiers.md).
