# Paquets expérimentaux : moteur unifié, application et API

Ces paquets de la branche `feature/moteur-natif-unifie` ne remplacent pas la release
publique 0.5.0. Leur nom inclut `unified`, la version source et le commit testé.
Ils ne sont pas signés pour distribution ni notariés. Les conditions de licence
et de redistribution restent celles des [composants tiers](composants-tiers.md).

## Contenu

Une seule copie des trois modèles et du runtime partagé, avec :

- **Windows x86-64** : `Transcrimoi.exe`, interface graphique ;
  `transcrimoi-cli.exe`, launcher console pour CLI/API ; conserver `_internal` à côté.
- **Linux x86-64** : `transcrimoi` et `transcrimoi-cli`, avec `_internal`.
- **macOS Apple Silicon** : `transcrimoi-unified.app` ; launcher CLI à
  `transcrimoi-unified.app/Contents/MacOS/transcrimoi-cli`.

Le worker commun et FFmpeg sont embarqués. Les anciens `parakeet-cli`/`diarize`
ne sont pas distribués dans ce paquet. Aucun Python, FFmpeg ou téléchargement de
modèle supplémentaire n’est nécessaire sur la machine de test.

Dans ce paquet gelé, la fenêtre et la CLI choisissent le moteur unifié par défaut.
Le comportement développeur et l’ancien packaging ne changent pas : pas de
basculement silencieux de la release existante.

## Télécharger depuis Actions

Le workflow **Unified preview** construit et teste les trois systèmes sur cette
branche, avec des droits en lecture seule sur le dépôt : il ne crée ni tag ni
release. Les rapports de test sont dans des artefacts séparés.

- Artefact `transcrimoi-installer-windows-x86_64` : extraire le ZIP Actions puis
  lancer le fichier `*-setup.exe`. Installation Windows décrite ci-dessous.
- Artefact `transcrimoi-unified-windows-x86_64` : variante portable, ZIP Actions contenant directement
  l’application. Extraire entièrement dans un **nouveau dossier vide**, puis ouvrir
  `Transcrimoi.exe`. Ne pas déplacer seulement les exécutables.
- Artefacts Linux/macOS : extraire l’enveloppe Actions puis l’archive `.tar.gz` ou
  `.app.zip` interne. Conserver permissions et liens symboliques. Le SHA-256 fourni
  concerne cette archive interne, pas le ZIP généré par Actions.

Les artefacts expirent après sept jours. La création d’une vraie release reste une
décision ultérieure, après tests Windows/macOS et vérifications de distribution.

## Installer sous Windows

L’installateur expérimental est fabriqué avec [Inno Setup](https://jrsoftware.org/isinfo.php),
à partir du même paquet GUI + CLI déjà testé. Sa qualification d’installation et de
désinstallation doit réussir dans Actions avant publication de cet artefact.

- Installation **pour l’utilisateur courant, sans élévation**, par défaut dans
  `%LOCALAPPDATA%\Programs\Transcrimoi Experimental`.
- Entrée **Transcrimoi (expérimental)** dans les applications installées, avec
  version, éditeur et désinstalleur ; identité séparée d’une future installation stable.
- Assistant en français, raccourci du menu Démarrer et raccourci bureau facultatif.
- GUI, CLI, modèles et FFmpeg installés ensemble, sans téléchargement supplémentaire.

Fermer Transcrimoi et ses traitements CLI avant installation ou désinstallation.
Les médias, exports et dossiers de travail doivent rester hors du dossier du programme.
La désinstallation retire les fichiers installés et raccourcis, pas les caches et
travaux utilisateur ; aucun effacement récursif d’AppData n’est configuré. Les
migrations et mises à jour vers de futures versions restent à qualifier.

La CLI installée peut être interrogée dans PowerShell :

```powershell
& "$env:LOCALAPPDATA\Programs\Transcrimoi Experimental\transcrimoi-cli.exe" api --protocol-version 1 capabilities
```

L’installateur n’est **pas signé pour distribution**. Son entrée dans Windows et le
champ éditeur ne valent pas une signature de confiance et n’évitent pas les alertes
SmartScreen/antivirus. Il ne modifie pas les protections du poste.

## Utiliser l’API sans Python

```text
transcrimoi-cli api --protocol-version 1 capabilities
transcrimoi-cli api --protocol-version 1 run --request <fichier-absolu.json>
```

Sous Windows, le nom est `transcrimoi-cli.exe`. Dans l’application macOS, utiliser
le chemin complet indiqué plus haut.

Les capacités contiennent `runtime_defaults` : chemins absolus `project_root`,
`engine_build`, `models_dir`, `ffmpeg`, adaptés à l’emplacement réel du paquet.
L’hôte les recopie dans sa requête avec les chemins de média, export, travail et
un nouveau `run_id`. Aucun chemin du dépôt de compilation n’est requis.

Pour le client [Node/Electron](../examples/sonalpi-cli-client.mjs), utiliser le
launcher comme `executable` et `argsPrefix: []`. Les progressions sont disponibles
en direct. Garder stdin ouvert, drainer les deux canaux et importer seulement après
terminal, sortie 0 et vérification du résultat. Voir le [contrat API](api-cli.md).

## Construire et vérifier

Le build complet est effectué dans **GitHub Actions**, avec Python 3.12 et Node 22.
En local, un seul environnement `.venv` suffit aux tests et au développement ; aucun
second environnement de packaging n’est demandé.

Commandes utilisées par la CI, depuis le dépôt préparé avec compilateur et FFmpeg :

```bash
python scripts/prepare_backend.py --download-models --jobs 3
python scripts/build_unified_engine.py --jobs 3
python scripts/build_unified_desktop.py
```

Les builds sont séparés de l’ancien paquet : `build/unified-engine`,
`build/unified-desktop` et `dist/unified`. Un dossier de build existant n’est pas
écrasé ; choisir un nouveau `--work-dir` pour une autre tentative.

Le script collecte les notices, construit les deux launchers, recalcule l’empreinte
du worker final, archive, puis **teste l’archive extraite dans un chemin Unicode**,
avec un répertoire courant temporaire hors du dépôt et sans Python/FFmpeg hôte dans PATH. Il vérifie :

- GUI gelée, icône et silence avec le runtime commun ;
- CLI gelée sans import Qt, un worker pour les deux phases et réexport sans recalcul ;
- Node → launcher API, capacités, progression, résultat vérifié et annulation.

Sur macOS, la signature ad hoc technique est refaite après les dernières ressources,
sans resigner les binaires déjà empreintés ; ce n’est pas une signature d’éditeur
ni une notarisation. Les signatures/manifestes devront être réactualisés pour une
future signature de distribution.

### Construire l’installateur Windows

Après le paquet unifié, la CI Windows utilise Inno Setup 6.3+ déjà présent sur
`windows-2022` (ou `--iscc` pour préciser le compilateur), sans second venv :

```powershell
python scripts/build_windows_installer.py
```

Le script vérifie le rapport du paquet et les empreintes, compile le fichier dans
`dist/windows-installer/`, puis l’installe silencieusement dans un chemin Unicode
sur le compte CI propre. Il contrôle l’entrée HKCU de désinstallation et les
raccourcis, rejoue les diagnostics GUI/CLI/API depuis les fichiers installés, puis
désinstalle et vérifie la conservation d’exports et fichiers utilisateur. Le contrôle
refuse une installation expérimentale préexistante ; ne pas le lancer sur son
installation personnelle. Rapports : `build/windows-installer/`, hors de l’artefact
installateur. Le SHA-256 est produit seulement après réussite de ces vérifications.

Les rapports du paquet portable sont sous `build/unified-desktop/self-test/`, pas dans le ZIP destiné
à l’utilisateur. Le fait qu’un build et ses tests passent ne garantit pas l’absence
d’alertes antivirus ou de restrictions sur un poste administré.
