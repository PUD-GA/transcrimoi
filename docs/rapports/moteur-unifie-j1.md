# Moteur unifié — démarrage du jalon J1

**Portée : audit du code verrouillé et premiers tests de contrat.** Aucun moteur
unifié n’est encore compilé ni intégré au produit. Les essais décrits ici sont
locaux sous Linux, pas une qualification Windows ou antivirus.

Voir le [plan](../plan-moteur-natif-unifie.md) et le
[contrat expérimental](../contrat-moteur-unifie.md).

## Référence conservée

- Application de référence : `46ff7677e456681a8ce1158dfb849d7912a23135`.
- parakeet.cpp : `2eac2e77d9c7ef8899f7a86a46e693ac5ac1a5cd`.
- GGML : `e705c5fed490514458bdd2eaddc43bd098fcce9b`.
- Options CPU portables et modèles : ceux de `backend.lock.json`, inchangés.
- Copie locale des binaires, manifests et correctifs natifs :
  `build/engine-reference-legacy/`, avec inventaire `reference.json`.

Les empreintes du verrou, des deux binaires et des diffs natif/GGML ont été
comparées au manifeste avant copie. SHA-256 des exécutables Linux de référence :

| Exécutable | SHA-256 |
|---|---|
| `parakeet-cli` | `1f0e0ec1471a8096873e59a29576ef51bfedee1fe4f729d1839e31306db0febe` |
| `diarize` | `9ce14a301d7a10ca9cb56c19e9d33bdef0e2b29e86a7ffa5ea82e333c185a994` |

Ces empreintes ne décrivent pas les paquets Windows/macOS. La copie sous `build/`
est locale et ignorée par Git : elle n’est ni une sauvegarde distante ni une pièce
jointe de release. Les commandes et versions verrouillées permettent de préparer
une autre référence, sans promettre des binaires identiques entre compilateurs.

Les trois modèles du produit sont absents de `models/` au moment de ce relevé.
**Aucune parité d’inférence, mesure de mémoire ou mesure de temps n’a donc été
établie pour ce chantier.** Ne pas confondre les tests de protocole avec ces essais.

## Audit des API et décisions

Chemins ci-dessous relatifs à `vendor/parakeet.cpp/`, dans le commit verrouillé
avec `scripts/patches/0001-processing-progress.patch` appliqué.

### ASR avec VAD : conserver le chemin C++ instrumenté

`examples/cli/main.cpp`, `cmd_transcribe_vad`, charge `pk::Model` et
`pk::SileroVad`, applique `default_segmenter_opts(kSilero)` avec `max_seg_sec = 30`,
et appelle `Model::transcribe_pcm_vad_with_timestamps` en décodeur TDT.
`transcription_to_json` sérialise ensuite le résultat au format existant.

Le rappel `Model::ProgressFn` du correctif local fournit VAD, encodage et décodage.
La fonction C `parakeet_capi_transcribe_path_json_vad_with` réalise aussi l’ASR/VAD,
mais ne transmet pas ce rappel. L’utiliser telle quelle ferait perdre la progression
détaillée. La cible J2 réutilisera donc les fonctions C++ instrumentées et les mêmes
paramètres, sans nouveau mode streaming ASR ni changement de découpage.

L’ASR court-circuite le VAD pour certains médias courts dans `src/model.cpp`.
Conserver ce comportement et tester aussi les cas longs, silencieux et avec plus
de 16 segments. Un test sur un silence court ne valide pas la voie segmentée.

### Diarisation : conserver le streaming « model »

`examples/cli/diarize.cpp`, `diarize_stream`, utilise :

- `parakeet_capi_load` et contrôle du type du modèle ;
- `parakeet_capi_diarize_stream_begin_latency(..., PARAKEET_DIAR_LATENCY_MODEL)` ;
- alimentation par morceaux de 1600 échantillons, soit 100 ms ;
- `parakeet_capi_diarize_stream_time` pour la durée réellement analysée ;
- libération de chaque tableau de segments, du stream, puis du contexte ;
- tri par début et locuteur, sérialisation des temps à deux décimales.

Le nouveau moteur doit reproduire cette sémantique, y compris l’alimentation finale.
Le champ historique `speakers: 8` est une capacité, pas un nombre observé : ne pas
le réinterpréter. Les locuteurs observés restent déterminés à partir des segments.

### Ressources et réglages globaux : point de vigilance majeur

- L’ABI C annoncée par `src/parakeet_capi.cpp` est **11** dans ce commit.
- `parakeet_capi_free` détruit le contexte et ses `unique_ptr`. Un stream emprunte
  son contexte : libérer d’abord le stream et ses résultats, puis le contexte.
- `pk::set_num_threads` règle un override **global au processus**. L’ASR actuel
  reçoit `--threads`, mais le processus de diarisation distinct ne reçoit pas
  cet override. Dans un processus commun, il faut rétablir l’override à zéro avant
  diarisation pour préserver sa politique native actuelle, et vérifier ce point
  avec des tests/mesures plutôt que propager silencieusement les threads ASR.
- `src/ggml_graph.cpp` conserve un backend et son allocateur global. Détruire les
  modèles ne suffit pas à démontrer que sa mémoire est rendue au système.
- `pk::shutdown_backend()` existe et permet de libérer ce backend, puis de le
  recréer au prochain usage. Prévoir son appel à la frontière des phases **après**
  destruction de tous les modèles, streams et poids concernés. Ne pas modifier
  l’allocateur persistant pendant l’inférence.
- Pas de mécanisme général d’annulation exposé par les API auditées. Prévoir une
  surveillance du canal de contrôle et des points d’annulation coopératifs ;
  conserver un arrêt forcé borné si un calcul ne rend pas la main.

Les API combinées SAS/scene ne sont pas un remplacement direct : elles changent
le chemin de calcul ou font coexister plusieurs contextes. Leur adoption ne fait
pas partie de ce chantier de conservation du comportement.

### Frontière des checkpoints

`transcrimoi/job.py` valide actuellement le fichier d’une phase, puis enregistre
son empreinte dans `state.json`. Un unique appel natif qui n’exposerait ses résultats
qu’à sa sortie empêcherait de conserver ce checkpoint entre ASR et diarisation.

Décision : publication par phase et acquittement explicite. Le contrôleur valide,
promeut le résultat et enregistre son checkpoint avant d’autoriser la suite. Les
messages de progression et les fichiers `.part` ne valent jamais validation.

Les anciens checkpoints ne seront pas migrés automatiquement vers la nouvelle
provenance. Une nouvelle exécution native reçoit un `run_id` et un dossier propres,
sans supprimer les anciens dossiers de travail.

## Première implémentation et essais exécutés

`transcrimoi/engine_protocol.py` définit le préfixe et les événements de la version
interne 1, vérifie les JSON et fournit une machine d’états sans I/O ni Qt. Le module
n’est pas encore appelé par le pipeline livré.

`tests/test_engine_protocol.py` : **18 tests réussis**, sans inférence. Ils couvrent
les trois sélections de phases, les acquittements, la séquence, les identifiants,
les schémas, les tailles, les chemins d’artefacts, les compteurs, les erreurs, les
commandes d’annulation et l’échec après un résultat ASR déjà acquitté. Ils ne testent
pas encore le transport natif ni la durabilité effective d’un checkpoint.

Commande exécutée pour les tests natifs de référence :

```bash
ctest --test-dir build/native -C Release \
  -R '^(test_sas_merge|test_vad_segmenter|cli_version_long)$' --output-on-failure
```

Résultat : **3 tests réussis**. Aucun modèle n’est utilisé par ces tests.

## Prochaines étapes

1. Compléter la validation de requête et le transport borné des messages, y compris
   lignes fragmentées, fermeture du parent et délai d’acquittement.
2. Figer les requêtes/capacités de la CLI externe sans Qt, sans annoncer SonalPi livré.
3. Préparer les modèles et les médias de référence, puis relever les résultats,
   temps et mémoire avant de comparer au futur moteur commun.
4. Ajouter la cible CMake commune et son cycle de vie RAII ; vérifier les chemins
   Unicode sous Windows et les réglages globaux à la transition des phases.
5. Intégrer le moteur seulement après ces essais ; aucune release remplacée ici.
