# Progression pendant les étapes longues

## Fonctionnement livré

La barre globale indique les étapes terminées sur sept. Une seconde jauge apparaît
lorsque le moteur natif fournit des mesures :

- **Transcription** : le texte distingue les segments encodés des segments réellement
  transcrits. La jauge ne compte que les segments décodés. Le moteur encode les
  segments individuellement, puis les décode par groupes de **16 maximum**.
- **Distinction des locuteurs** : durée audio effectivement analysée / durée totale.
  Le mode `model` calcule par blocs d’environ **21,12 secondes d’audio** : la jauge
  avance donc par paliers, pas toutes les 100 ms d’alimentation du moteur.
- Le chargement des modèles et l’analyse VAD initiale sont signalés sans pourcentage.
  Pour un média d’au plus 30 secondes, le chemin court de transcription produit
  seulement les mesures 0/1 puis 1/1 ; un silence long peut produire 0/0 segment.

La jauge détaillée disparaît au changement d’étape. Une étape réutilisée n’est pas
recalculée et ne produit pas de mesures intermédiaires. Après une erreur ou une
annulation, la dernière mesure reçue reste visible ; un nouveau lancement remet
les jauges à zéro. Les événements en attente sont ignorés après une annulation.

Aucune mesure ne prétend estimer précisément le temps restant. Le nombre de segments
n’est pas proportionnel au coût de calcul, et leur longueur varie.

## Installation et compatibilité

Le correctif `scripts/patches/0001-processing-progress.patch` est appliqué de façon
idempotente par `scripts/prepare_backend.py` au commit verrouillé dans
`backend.lock.json`, sans modifier le découpage, les groupes de décodage, les modèles
ou le cache des locuteurs. La sortie JSON finale conserve son format.

Pour une installation développeur déjà préparée :

```bash
python scripts/prepare_backend.py --jobs 4
```

Il n’est pas nécessaire de retélécharger les poids. Le manifeste `build/backend.json`
annonce `progress_protocol: 1` et trace le diff natif par SHA-256, en plus des empreintes
binaires existantes. L’application n’ajoute `--progress` qu’aux moteurs qui annoncent
ce protocole ; les anciens moteurs fonctionnent toujours avec la seule barre globale.
Les paquets autonomes construits par le script incluent les moteurs corrigés.
Comme toute modification de la provenance du moteur, cette recompilation change
l’identité de travail et peut conduire à recalculer une transcription précédente.

## Protocole

Les mesures sont optionnelles et émises sur **stderr**, immédiatement vidées avec
`fflush`. **stdout** reste réservé au résultat JSON final. Aucun mot transcrit ni
identité de locuteur ne figure dans les événements de progression.

Une ligne est constituée du préfixe ASCII `TRANSCRIMOI_PROGRESS `, puis d’un JSON :

```text
TRANSCRIMOI_PROGRESS {"stage":"encoding","completed":37,"total":120}
TRANSCRIMOI_PROGRESS {"stage":"decoding","completed":32,"total":120}
TRANSCRIMOI_PROGRESS {"stage":"diarization","completed":750.0,"total":2100.0}
```

`stage` vaut `loading`, `vad`, `encoding`, `decoding` ou `diarization`.
`completed` et `total` sont des nombres finis avec `0 <= completed <= total`.
Les compteurs sont entiers sauf pour `diarization`, dont l’unité est la seconde.
`loading` et `vad` utilisent 0/1 ; ils signalent une activité, pas une durée connue.
Les lignes ordinaires, inconnues, incohérentes ou de plus de 4096 octets sont ignorées
par le lecteur, mais restent intégralement conservées dans le journal.

`transcrimoi/process.py` lit le journal sur disque pendant son attente de 100 ms,
par blocs de 64 Kio, sans pipe pouvant bloquer le moteur. `ProgressReader` conserve
au plus 4096 octets de ligne incomplète. Une lecture finale récupère les événements
émis juste avant la fin du processus, y compris sans saut de ligne final.
L’annulation reste vérifiée entre les lectures et avant le relais des événements.

`Job.emit` ajoute `phase: asr|diarization` et `status: progress` aux mesures du moteur
correspondant. L’interface les reçoit par les signaux Qt existants ; le thread de
travail n’accède jamais aux widgets. Ces mesures n’écrivent pas de checkpoints.

## Points d’instrumentation natifs

Analyse du commit **`2eac2e77d9c7ef8899f7a86a46e693ac5ac1a5cd`** de
[`mudler/parakeet.cpp`](https://github.com/mudler/parakeet.cpp/tree/2eac2e77d9c7ef8899f7a86a46e693ac5ac1a5cd),
et non de la dernière version amont :

- [`examples/cli/main.cpp`, lignes 530–588](https://github.com/mudler/parakeet.cpp/blob/2eac2e77d9c7ef8899f7a86a46e693ac5ac1a5cd/examples/cli/main.cpp#L530-L588) :
  chemin ASR utilisé (`transcribe --json --vad`), sérialisation JSON après le calcul.
- [`src/model.cpp`, lignes 496–533](https://github.com/mudler/parakeet.cpp/blob/2eac2e77d9c7ef8899f7a86a46e693ac5ac1a5cd/src/model.cpp#L496-L533) :
  coupes VAD et court-circuit pour les médias courts. Le rappel optionnel transmet
  l’analyse VAD, le nombre de segments et le cas sans segment.
- [`src/model.cpp`, lignes 756–820](https://github.com/mudler/parakeet.cpp/blob/2eac2e77d9c7ef8899f7a86a46e693ac5ac1a5cd/src/model.cpp#L756-L820) :
  rappels après chaque encodage, puis avant et après le décodage groupé. Un compteur
  dans la seule boucle d’assemblage finale serait inutile : le calcul serait déjà fini.
- [`include/parakeet_capi.h`, lignes 749–756](https://github.com/mudler/parakeet.cpp/blob/2eac2e77d9c7ef8899f7a86a46e693ac5ac1a5cd/include/parakeet_capi.h#L749-L756) :
  `parakeet_capi_diarize_stream_time` mesure l’audio réellement analysé, pas simplement fourni.
- [`examples/cli/diarize.cpp`, lignes 18–55](https://github.com/mudler/parakeet.cpp/blob/2eac2e77d9c7ef8899f7a86a46e693ac5ac1a5cd/examples/cli/diarize.cpp#L18-L55) :
  consultation de cette mesure après chaque alimentation réussie du moteur et émission
  seulement lorsqu’elle change, avec la durée totale du WAV.

Passer à l’ASR `--stream` n’est pas une alternative équivalente : le CLI refuse
`--vad` et `--json` avec ce mode, qui utilise un autre chemin d’inférence.

## Validation

Les tests Python couvrent le protocole, les lignes fragmentées ou trop longues,
les diagnostics mélangés, la remontée en direct avant la fin d’un processus, la
dernière mesure, l’erreur, l’annulation, les reprises, les anciens moteurs et le
chemin complet processus → Job → signaux Qt → widgets. L’inférence y est simulée ;
les JSON et exports de ces doubles restent identiques avec/sans progression.
Les tests de préparation couvrent aussi l’application idempotente des correctifs
et le refus de sources incompatibles.

Les deux exécutables corrigés ont été compilés sous Linux et les tests natifs sans
modèles `test_sas_merge` et `test_vad_segmenter` exécutés. La validation comparative
sur de vrais poids (audio court, silence long, plus de 16 coupes VAD) et la validation
native Windows/macOS restent à effectuer : les modèles ne sont pas présents dans
l’environnement de développement utilisé pour cette modification.
