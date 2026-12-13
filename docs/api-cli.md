# API CLI v1 — intégration dans SonalPi/Electron

**Implémentée sur la branche expérimentale, testée sous Linux.** Cette API ne fait
pas partie du ZIP public Windows. Le [packaging expérimental GUI + CLI](paquets-unifies.md)
est préparé pour une qualification dans GitHub Actions sur les trois OS ; ces
builds ne sont pas encore validés. Le protocole est indépendant de la
version de l’application, du worker natif et du schéma des résultats.

## Ce que SonalPi peut afficher

L’hôte reçoit les événements **pendant** le calcul, sans analyser les journaux :

- étape courante et étapes globalement terminées ;
- transcription : segments encodés puis segments réellement décodés ;
- diarisation : durée audio effectivement analysée / durée totale ;
- phases réutilisées lors d’une reprise ;
- succès, erreur ou annulation, puis résultat JSON vérifiable.

Une phase de chargement/VAD est une activité, pas une estimation du temps restant.
La progression ne contient aucun mot transcrit ni identité de locuteur.

## Commandes et négociation

Depuis le dépôt préparé, avec son environnement Python :

```bash
python -m transcrimoi api --protocol-version 1 capabilities
python -m transcrimoi api --protocol-version 1 run --request /chemin/absolu/request.json
```

`api --help` renvoie les capacités en JSON. Les erreurs d’arguments de cette API
sont également structurées, pas des messages d’usage sur stdout. L’ancienne CLI
`transcribe --json-events` reste disponible mais n’est pas ce contrat.

`capabilities` ne lit pas les modèles et ne lance pas de worker. Sa réponse indique
les versions API/résultat supportées, les fonctionnalités, les champs de requête,
les neuf formats, l’ordre des phases, les unités, les commandes de contrôle et les limites. Cela ne prouve pas que le runtime
est installé ou approuvé par l’antivirus. La v1 utilise le runtime **unifié choisi
explicitement**, sans repli sur les anciens CLI. Le champ `experimental` vaut `true`.

Dans un paquet gelé unifié, `runtime_defaults` fournit les chemins absolus embarqués
`project_root`, `engine_build`, `models_dir` et `ffmpeg`. L’hôte les recopie dans sa
requête ; ces champs restent obligatoires et les vérifications ne sont pas supprimées.
Depuis Python ou un ancien paquet, `runtime_defaults` vaut `null` : l’hôte configure
explicitement ses chemins. Les capacités ne vérifient pas les empreintes des modèles.

Exemple de fin de commande de capacités :

```json
{"protocol_version":1,"run_id":null,"seq":1,"event":"capabilities","capabilities":{"protocol_versions":[1],"result_schema_versions":[1]}}
```

La vraie réponse contient les autres capacités décrites ci-dessus.

## Requête de traitement

Fichier JSON UTF-8 régulier, de **64 Kio maximum**, désigné par un chemin absolu.
Tous les chemins de la requête doivent être absolus, dans la syntaxe de l’OS où
Transcrimoi s’exécute. Ne pas envoyer des chemins Windows à un processus Linux
sans adaptation des chemins par l’hôte.

```json
{
  "protocol_version": 1,
  "run_id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "source": "/donnees/entretien.wav",
  "output": "/donnees/entretien.srt",
  "work_dir": "/travaux/entretien",
  "project_root": "/opt/transcrimoi",
  "engine_build": "/opt/transcrimoi/build/unified-engine/engine-build.json",
  "format": "sonal-srt",
  "threads": 4
}
```

| Champ | Règle |
|---|---|
| `protocol_version` | Entier `1`, pas un booléen. |
| `run_id` | 32 caractères hexadécimaux minuscules, nouveau par invocation. |
| `source` | Média local ; FFmpeg effectue la préparation audio. |
| `output` | Export demandé, extension compatible avec le format. Doit être absent. |
| `work_dir` | Checkpoints et journaux réutilisables, hors du média et de l’export. |
| `project_root` | Runtime avec `backend.lock.json`, modèles par défaut et éventuel FFmpeg embarqué. |
| `engine_build` | Manifeste du worker expérimental dont l’empreinte est vérifiée. |
| `models_dir` | Optionnel : dossier partagé des trois modèles, toujours vérifiés. |
| `ffmpeg` | Optionnel : exécutable précis. Sinon `project_root/bin/ffmpeg[.exe]`, puis PATH. |
| `format` | Optionnel : identifiant annoncé par les capacités ; défaut `sonal-srt`. |
| `threads` | Optionnel : entier de 1 à 1024, défaut 4 ; concerne l’ASR. |

Clés inconnues/dupliquées, Unicode invalide, NUL, nombres non finis et mauvais types
sont refusés. Une option `overwrite` n’existe pas dans la v1 : préserver les documents
et choisir un nouveau nom, y compris pour un réexport. Le média et l’export ne
doivent pas se trouver dans `work_dir`, réservé aux artefacts internes.

`run_id` identifie une **invocation API**, pas le travail réutilisable (`job_id`) ni
la session privée du moteur. Pour reprendre : même travail compatible et nouveau
`run_id`. Réutiliser un identifiant dont le dossier API existe est refusé.

## Flux stdout : NDJSON UTF-8

Une ligne JSON par événement, immédiatement écrite, sans BOM ni texte humain.
Limite : **65536 octets par ligne, saut de ligne compris**. L’hôte doit assembler
les lignes : un chunk Node n’est ni une ligne complète ni nécessairement une
frontière de caractère UTF-8.

Champs communs : `protocol_version`, `run_id`, `seq`, `event`. `seq` démarre à 1 et
est strictement consécutif, entier sûr jusqu’à `2^53-1`. `run_id` vaut `null` pour
les capacités et les erreurs avant validation de la requête.

| `event` | Contenu / signification |
|---|---|
| `started` | Requête structurée acceptée ; runtime pas encore nécessairement disponible. |
| `phase` | `phase`, `status`, `step`, `steps`, `completed_steps`, éventuellement `seconds`. |
| `progress` | `phase`, `stage`, `completed`, `total`, `unit`. |
| `completed` | Succès : `job_id`, descripteurs `result`/`output` et `summary`. |
| `cancelled` | Arrêt : `reason`, dossier de travail et indication sur l’existence de l’export. |
| `error` | Échec : objet `error` avec `code`, `message` et phase éventuelle. |
| `capabilities` | Réponse unique de la commande de capacités. |

Phases, dans l’ordre : `backend_verification`, `verification`, `audio`, `asr`,
`diarization`, `assignment`, `export`. Un événement `phase.status` vaut `started`,
`completed` ou `reused`. `step` commence à 1, `steps` vaut 7. Le début d’une phase
confirme la fin des précédentes ; la vérification du média n’a pas forcément son
propre événement de fin. `completed_steps` permet une barre globale à sept étapes.

Deux exemples de mesures, extraits de flux différents :

```json
{"protocol_version":1,"run_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","seq":8,"event":"progress","phase":"asr","stage":"decoding","completed":16,"total":34,"unit":"segments"}
{"protocol_version":1,"run_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","seq":15,"event":"progress","phase":"diarization","stage":"diarization","completed":42.24,"total":120,"unit":"seconds"}
```

- `loading`, `vad` : unité `activity`, activité 0/1, pas un pourcentage temporel.
- `encoding`, `decoding` : unité `segments`, compteurs entiers. Seul `decoding`
  représente les segments transcrits ; l’encodage est une préparation.
- `diarization` : unité `seconds`, nombres finis, durée réellement analysée.
- ASR sans segment : `0/0`, ne pas diviser par zéro. Une phase `reused` ne produit
  pas de mesures intermédiaires. Les fins de phase restent l’autorité, même si une
  mesure flottante n’atteint pas exactement la durée totale.

L’hôte peut afficher `completed / total` et un pourcentage si `total > 0`, avec un
libellé adapté au stage. Ne pas transformer ces compteurs en ETA sans autre modèle.

## Fin réussie et résultat à importer

`completed` décrit :

- `result` : `schema_version`, chemin absolu, SHA-256 et taille en octets ;
- `output` : format, chemin absolu, SHA-256 et taille de l’export ;
- `summary` : durée, nombres de mots/segments, locuteurs observés et omissions.

Le JSON neutre est copié depuis le résultat validé en mémoire vers
`work_dir/api-runs/<run_id>/result.json`. L’application ne régénère pas cette copie
lors d’un autre réexport ; l’hôte peut donc l’importer sans dépendre du `result.json`
mutable à la racine du travail. Une empreinte détecte une modification extérieure.

Le schéma de résultat 1 contient notamment :

- `schema_version`, `job_id`, `duration` ;
- `words` : mots attribués, chacun avec `word: {start, end, text, confidence}`,
  `speaker` nullable et `reason` ;
- `turns` : intervalles `start`, `end`, `speaker` de diarisation ;
- `cues` : segments `start`, `end`, `text`, `speaker` ;
- `speakers_observed`, compteurs et détails des marqueurs omis.

Les temps sont en secondes du média original. Un numéro de locuteur n’est pas
l’identité reconnue d’une personne. SonalPi reste responsable de son modèle
documentaire, de la correction et du codage qualitatif.

**Importer seulement après `completed` ET sortie du processus avec code 0**, puis
vérifier le chemin attendu, la taille, le SHA-256 et le schéma. Une barre globale
arrivée à sept étapes ne remplace pas cette vérification finale.

## Contrôle stdin : annulation et déconnexion

Garder stdin ouvert pendant le traitement. Une commande complète, en UTF-8,
terminée par LF, de **4096 octets maximum** :

```json
{"protocol_version":1,"run_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","command":"cancel"}
```

C’est la seule commande v1. Mauvaise version/clé/commande/exécution, ligne tronquée
ou trop longue : erreur de contrôle et arrêt du calcul. Les acquittements natifs
restent privés au contrôleur ; l’hôte n’a pas à les envoyer.

- Fermer stdin sans commande signifie déconnexion de l’hôte : annulation avec
  `reason: parent_closed`.
- Une commande valide donne `reason: requested`. SIGINT/SIGTERM, lorsqu’ils sont
  disponibles comme signaux, donnent `reason: signal`.
- L’API surveille stdin pendant le calcul, interrompt ses processus et conserve
  les checkpoints déjà validés. Les gros SHA-256 ont aussi des points d’annulation.
- Une annulation est coopérative à l’échelle de l’API ; après finalisation elle
  peut arriver trop tard. Utiliser le terminal effectivement reçu comme résultat.
- `cancelled` indique `output_path` et `output_exists`. Un export peut avoir été
  publié juste avant l’annulation ; ou avoir préexisté. **Ne pas le supprimer
  automatiquement et ne pas l’importer comme un succès.** Choisir un nouveau nom
  s’il existe lors d’une reprise.

Sous Electron, envoyer la commande JSON plutôt qu’utiliser `child.kill()` comme
annulation normale : sous Windows celui-ci peut tuer brutalement le contrôleur.
L’hôte doit gérer séparément une éventuelle stratégie d’arrêt forcé de l’arbre,
avec un délai de grâce, notamment si un exécutable ne respecte plus le protocole.

## Backpressure, fermeture et erreurs

L’hôte doit **drainer stdout et stderr en continu**. Les sorties de calcul et les
journaux natifs restent sur disque ; stderr de l’API contient seulement de courts
diagnostics humains. Ne pas faire de rendu bloquant ou de gros import dans un
callback de lecture d’événement.

La sortie a une queue bornée de 64 événements. Si l’hôte ne lit plus ou ferme
stdout, l’API arrête le calcul ; elle n’accumule pas une queue sans limite et ne
reste pas bloquée indéfiniment à la fermeture. Un terminal peut être impossible
à livrer sur un canal cassé : le code de sortie et l’absence de terminal sont
alors déterminants.

| Sortie | Signification |
|---:|---|
| 0 | Capacités transmises, ou succès `completed` transmis. |
| 1 | Échec de traitement, runtime indisponible, I/O ou document déjà existant. |
| 2 | Erreur de version, requête, arguments ou contrôle. |
| 3 | Canal de contrôle/sortie indisponible ou client ne drainant plus stdout. |
| 130 | Annulation ou déconnexion. |

Codes structurés : `unsupported_protocol`, `invalid_request`, `invalid_control`,
`backend_unavailable`, `output_exists`, `io_error`, `processing_failed`,
`internal_error`, `control_unavailable`, `output_unavailable`. Les messages humains
ne sont pas un contrat de parsing ou de traduction. Une erreur
`unsupported_protocol` indique aussi `supported_protocol_versions: [1]`.

## Exemple Node/Electron

L’[adaptateur d’exemple](../examples/sonalpi-cli-client.mjs) fournit
`readCapabilities` et `startTranscription`, sans dépendance Electron. Il valide
versions, séquences, chemin, taille et empreinte du résultat, et expose `cancel()`
et `disconnect()`. Il impose localement une limite d’import de 128 Mio.

Schéma d’intégration dans le **processus principal** Electron :

```javascript
const options = { executable: pythonPath, argsPrefix: ['-m', 'transcrimoi'] };
await readCapabilities(options);
const task = await startTranscription({
  ...options,
  requestPath,
  onEvent: event => mainWindow.webContents.send('transcription:event', event),
});
// Le bouton Annuler appelle task.cancel() via un IPC validé par l’hôte.
const { result } = await task.promise;
// Importer ici result.words / result.turns / result.cues dans le projet SonalPi.
```

Pour le launcher `transcrimoi-cli[.exe]` des paquets unifiés expérimentaux,
`argsPrefix` est vide. Le ZIP GUI public 0.5.0 ne constitue pas ce launcher.
Garder les appels de processus dans le main
Electron ; valider les chemins et les demandes IPC dans SonalPi, sans donner un
accès Node arbitraire au renderer.

Il ne s’agit pas encore d’un module installé dans SonalPi : son import de documents
reste à écrire dans ce logiciel. La signature et les politiques antivirus restent
également indépendantes de cette API. Voir le [rapport d’essais](rapports/api-cli-v1.md).
