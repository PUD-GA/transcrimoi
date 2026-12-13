# Contrat expérimental du moteur unifié — version 1

**Travail de branche, non livré.** Le runtime actuel utilise toujours deux CLI.
La validation des événements est implémentée dans `transcrimoi/engine_protocol.py`.
Le worker natif et son transport sont implémentés dans `scripts/native/engine/`.
Ils sont désormais intégrés à `Job` via `engine_process.py`, avec sélection explicite
du backend expérimental, et testés sous Linux. L’[API CLI externe v1](api-cli.md)
est également implémentée sur la branche. Voir le [plan](plan-moteur-natif-unifie.md), les
[essais J2](rapports/moteur-unifie-j2.md) et l’[intégration J3](rapports/moteur-unifie-j3.md).

## Deux interfaces, deux contrats

1. **Interne** : contrôleur Python ↔ moteur natif, décrit ci-dessous. Le contrôleur
   conserve la responsabilité des empreintes, de la validation, des checkpoints,
   de la conversion, de l’attribution et de l’export.
2. **Externe** : application hôte ↔ CLI Transcrimoi sans Qt, décrite en fin de page.
   Elle couvre toute la chaîne et ne donne pas à SonalPi les responsabilités du
   contrôleur interne. La CLI actuelle `--json-events` n’est pas encore ce contrat.

Les deux versions évoluent indépendamment de la version de l’application et de
celle des résultats JSON. Aucun client ne doit découvrir ses capacités en
analysant des messages destinés aux humains.

## 1. Requête interne (prototype J2 implémenté)

Commande : `transcrimoi-engine run --request <fichier-absolu.json>`.
Aucun shell, aucun texte transcrit dans les arguments. Le manifeste UTF-8 est
limité à 64 Kio ; les champs inconnus, dupliqués, types incorrects et nombres non
finis sont refusés avant le chargement des modèles.

| Champ | Contrat |
|---|---|
| `protocol_version` | Entier `1`, jamais un booléen. |
| `run_id` | 32 caractères hexadécimaux minuscules, nouvel identifiant à chaque lancement. |
| `job_id` | SHA-256 de la provenance calculée par le contrôleur, 64 caractères hexadécimaux. |
| `audio_path` | Chemin absolu du WAV validé, mono 16 kHz. |
| `work_dir` | Dossier absolu réservé à cette exécution, sous le travail déjà verrouillé. |
| `phases` | Exactement `["asr"]`, `["diarization"]` ou `["asr","diarization"]`. |
| `models` | Chemins absolus des modèles requis : `asr` + `vad`, et/ou `diarization`. |
| `threads_asr` | Entier de 1 à 1024, paramètre ASR uniquement. |
| `ack_timeout_seconds` | Entier de 1 à 300 ; défaut décidé par le contrôleur : 30 secondes. |

Le contrôleur vérifie modèles, moteur, paramètres et identité de travail avant le
lancement. Le moteur vérifie la forme de la requête, les fichiers nécessaires et
les types de modèles. Aucun chemin de sortie libre n’est accepté : il écrit
uniquement `asr.json` et/ou `diarization.json` dans son dossier d’exécution.

Le dossier propre au `run_id` évite de confondre un résultat ancien avec celui qui
vient d’être produit. Le contrôleur n’importe pas automatiquement des fichiers
trouvés dans un ancien dossier d’exécution. Aucune phase native manquante signifie
aucun lancement : une requête avec une liste vide n’est pas valide.

Commande de capacités : `transcrimoi-engine capabilities`. Elle produit un JSON
avec identifiant de composant, statut expérimental, versions des protocoles pris
en charge, phases et limites de taille supportées, sans charger de modèle.

## 2. Événements internes (validation implémentée)

Les événements sont mélangés aux diagnostics dans **stderr**, conservé sur disque
et lu en continu par le contrôleur. Chaque événement est une ligne UTF-8 :

```text
TRANSCRIMOI_ENGINE {"protocol_version":1,"run_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","seq":1,"event":"phase_started","phase":"asr"}
```

- Taille maximale : **4096 octets**, préfixe et saut de ligne compris.
- `seq` : entier de 1 à `2^53-1`, strictement consécutif, recommençant à 1 par exécution.
- Les champs communs sont exactement `protocol_version`, `run_id`, `seq`, `event`.
- Les champs supplémentaires dépendent du type ci-dessous ; pas de champ imprévu.
- Un journal sans le préfixe exact reste un journal, jamais une commande.
- Un événement préfixé malformé ou incompatible est une erreur de protocole : ne
  pas l’ignorer silencieusement, ce qui pourrait laisser le moteur attendre un ACK.
- Les sorties de calcul restent dans leurs fichiers ; stdout ne transporte pas
  de gros résultat JSON et doit être drainé sur disque.

| `event` | Champs supplémentaires | Effet |
|---|---|---|
| `phase_started` | `phase` | Débute la prochaine phase attendue. |
| `progress` | `phase`, `stage`, `completed`, `total` | Mesure réelle, sans checkpoint. |
| `result_ready` | `phase`, `artifact`, `bytes` | Résultat fermé et publié, attente d’ACK. |
| `completed` | Aucun | Toutes les phases demandées ont été acquittées. |
| `error` | `phase`, `code` | Fin en erreur ou annulation. |

`phase` vaut `asr` ou `diarization`. Pour une erreur globale uniquement, elle peut
valoir `null`. Les erreurs détaillées sont écrites dans le journal ; les codes
structurés sont `model_load`, `inference`, `output_io`, `protocol`, `cancelled`.

Progression : mêmes contraintes que le [protocole actuel](progression-traitement.md).
ASR autorise `loading`, `vad`, `encoding`, `decoding` ; diarisation autorise
`loading`, `diarization`. Les nombres sont finis, non booléens et cohérents ;
les compteurs hors diarisation sont entiers. Le cas ASR sans segment reste `0/0`.

Pour `result_ready`, `artifact` vaut exactement `asr.json` ou `diarization.json`
selon la phase ; `bytes` est un entier positif au plus égal à `2^53-1`. Un chemin
absolu, relatif avec traversée ou fichier `.part` n’est jamais accepté. L’annonce
ne prouve pas l’intégrité : Python doit lire le fichier dans le dossier attendu,
contrôler taille, schéma et horodatages, puis calculer sa propre empreinte.

## 3. Acquittement et machine d’états (validation implémentée)

```text
phase_started(asr)
  → progress* → result_ready(asr)
  → [validation et checkpoint par Python]
  → ack_result(asr)
  → phase_started(diarization)
  → progress* → result_ready(diarization)
  → [validation et checkpoint par Python]
  → ack_result(diarization)
  → completed + sortie 0
```

Le moteur ne commence jamais la phase suivante sans acquittement. Les modes
monophases suivent la même règle. Un événement `completed` ne suffit pas : la
supervision doit aussi vérifier la sortie normale du processus, lire les dernières
lignes et refuser tout calcul manquant.

Les commandes sont de petites lignes JSON UTF-8 sur **stdin**. Exemple :

```json
{"protocol_version":1,"run_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","command":"ack_result","phase":"asr","result_seq":3}
```

Le numéro doit être celui de l’événement `result_ready` en attente. L’ACK ne doit
être envoyé qu’après promotion du résultat vers le travail principal et écriture
atomique de son checkpoint. Si l’écriture du checkpoint échoue, arrêter le moteur
sans acquitter. `EngineSession.acknowledge_result` vérifie l’ordre mais ne réalise
ni validation de contenu ni I/O : `Job` réalise ces opérations avant que le
superviseur n’appelle cette méthode.

Annulation :

```json
{"protocol_version":1,"run_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","command":"cancel"}
```

Ce message ne valide aucune phase. Le moteur surveille aussi la fermeture de
stdin et le délai d’ACK ; pas de limite de 30 secondes sur un calcul d’inférence.
Le transport natif limite les commandes à 4096 octets et effectue une lecture
bornée aux frontières de phases et points de progression. Il reste coopératif :
le superviseur produit tente l’annulation, ferme stdin puis force l’arrêt si un
chargement ou un calcul ne répond pas. L’annulation graphique est intégrée en
mode expérimental. Un événement terminal sans sortie du processus est aussi
borné à trois secondes ; cela n’impose aucune limite de durée au calcul lui-même.

L’implémentation actuelle refuse les doublons, les événements hors séquence, les
mauvaises phases et les événements structurés d’une autre exécution. Le futur
superviseur doit isoler les journaux par exécution et ne pas relayer vers l’interface
les événements d’un traitement déjà annulé ou remplacé.

Un événement `error` peut terminer l’exécution à tout moment. Il ne valide aucun
résultat supplémentaire. Un crash ou une absence de message terminal donne une
erreur de supervision, sans supprimer les checkpoints déjà validés.

## 4. Reprise et compatibilité

- Conserver `asr` et `diarization` comme étapes indépendantes dans `state.json`.
- Réutiliser une étape seulement si identité de travail, provenance, schéma,
  empreinte et validation du contenu correspondent aux règles du contrôleur.
- Inclure l’identité du moteur unifié et ses protocoles dans la provenance.
- Refuser par défaut la réutilisation des checkpoints des anciens CLI : ne pas
  réécrire leur provenance pour les faire passer pour des résultats du nouveau moteur.
- Après échec de diarisation, conserver l’ASR déjà acquitté. Au prochain lancement,
  demander seulement `diarization` si l’ensemble des contrôles de reprise réussit.
- Un fichier `.part`, un événement de progression ou un résultat non validé et
  non enregistré par le contrôleur n’est pas un checkpoint. Une sauvegarde de
  checkpoint réussie reste valide si l’annulation ou la rupture du canal empêche
  ensuite la livraison de l’ACK. Celui-ci autorise la suite du moteur, il ne crée
  pas le checkpoint. Ne pas supprimer les anciens travaux de l’utilisateur.
- Un changement incompatible exige une nouvelle version du contrat concerné et
  une décision explicite de migration, jamais une interprétation approximative.

## 5. API CLI externe — SonalPi/Electron

La v1 est implémentée sur la branche expérimentale. Le contrat complet, les codes
de sortie et l’exemple Node se trouvent dans [API CLI v1](api-cli.md). Les
[essais d’intégration](rapports/api-cli-v1.md) distinguent simulations et vrais modèles.

Commandes :

```text
transcrimoi api --protocol-version 1 capabilities
transcrimoi api --protocol-version 1 run --request <requête-absolue.json>
```

La requête expose média, sortie, format, travail, paramètres et chemins des
composants. Elle ne demande pas à l’hôte de piloter les acquittements natifs.
Le cœur complet fonctionne sans Qt, y compris sans paquet PySide6 installé.

- stdout : uniquement des événements NDJSON UTF-8 versionnés et immédiatement vidés,
  avec `run_id`, `seq`, phase et état ; stderr : diagnostics humains sur disque.
- Capacités interrogeables sans modèle, précisant versions acceptées et chemins
  configurables. Version incompatible : erreur structurée avant calcul.
- Annulation portable via une commande JSON sur stdin ; fermeture du parent et
  arrêt forcé doivent aussi interrompre le moteur enfant. Pas de dépendance à un
  signal POSIX pour un client Electron sous Windows.
- Succès : événement terminal avec chemin et SHA-256 du résultat JSON, chemin et
  format de l’export ; résultat fermé et validé avant annonce. Les mots, temps,
  tours de parole et segments ne sont pas reconstruits depuis le SRT.
- La version du résultat est distincte du protocole d’événements. L’export choisi
  ne change pas la richesse du résultat disponible pour l’hôte.
- Échec ou annulation : événement terminal structuré, code de sortie documenté et
  checkpoints validés conservés. Une fin de processus sans événement terminal
  est traitée comme un échec par l’hôte.
- Aucun dialogue graphique, aucun port réseau, aucun format documentaire SonalPi
  imposé à Transcrimoi, aucun texte transcrit dans les événements de progression.

Les essais Python et Node couvrent progression, annulation, déconnexion,
backpressure et vérification de résultats. L’intégration réelle dans les documents
SonalPi et la qualification Windows/macOS restent à réaliser. Cette API n’est pas
encore distribuée dans le ZIP GUI public.
