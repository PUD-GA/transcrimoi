# Moteur unifié — J3, intégration opt-in au contrôleur

**Statut : intégration expérimentale sous Linux, non diffusée en release.**
La sélection par défaut reste le runtime à deux CLI. Le moteur commun doit être
choisi explicitement par un manifeste de build. Les essais Windows/macOS,
le packaging et la nouvelle API CLI externe versionnée ne sont pas déclarés livrés.
L’API a été implémentée ensuite sur la branche : voir le
[rapport complémentaire](api-cli-v1.md), sans modification de la release publique.

Voir le [plan](../plan-moteur-natif-unifie.md), le
[contrat](../contrat-moteur-unifie.md) et les [parités J2](moteur-unifie-j2.md).

## Intégration réalisée

### Backend et provenance

`UnifiedBackend.verified` vérifie le verrou, les pins parakeet/GGML, les options du
build, la version du protocole, l’empreinte du worker et les trois modèles. Il ne
dépend pas des anciens exécutables ou de leur manifeste. Le chemin du binaire doit
rester dans le dossier du manifeste ; les modèles peuvent être configurés dans un
dossier partagé, avec les mêmes contrôles de contenu.

La provenance porte une identité `runtime: unified`, le protocole et le manifeste
expérimental. Un dossier de travail des anciens CLI n’est pas repris comme s’il
avait été calculé par le moteur commun. Une erreur de sélection, d’intégrité ou de
calcul ne provoque **aucun repli automatique** sur l’ancien runtime.

### Un processus, deux checkpoints produit

`Job` détermine quelles phases sont déjà valides et ne demande au worker que les
phases manquantes : les deux, ASR seul ou diarisation seule. Si elles sont toutes
réutilisables, aucun worker n’est lancé. FFmpeg reste distinct pour une conversion
éventuellement nécessaire.

Pour chaque nouvelle exécution :

1. Créer un dossier unique `work/engine-runs/<run_id>/` et sa requête.
2. Recevoir les événements et les journaux sur disque via `engine_process.py`.
3. Au résultat disponible, refuser lien symbolique, fichier absent ou taille incohérente.
4. Valider le schéma et les horodatages du résultat dans le dossier d’exécution.
5. Promouvoir atomiquement le fichier dans `work/asr.json` ou `work/diarization.json`.
6. Relire, valider, calculer son empreinte et enregistrer le checkpoint dans le
   **vrai `state.json` du produit**, avec son `engine_run_id` et son journal.
7. Émettre l’événement de phase terminée, puis seulement envoyer l’ACK au worker.

Une annulation reçue après sauvegarde du checkpoint peut empêcher l’ACK sans
invalider ce résultat déjà validé. Un échec de sauvegarde restaure au contraire
l’état en mémoire avant de propager l’erreur : il ne doit ni envoyer l’ACK ni marquer
la phase comme terminée lors de la sauvegarde ultérieure de l’état d’échec.

Ces garanties concernent la reprise après erreur/arrêt de processus. Une résistance
complète à une coupure d’alimentation du système de fichiers n’est pas qualifiée.
Les anciens dossiers d’exécution restent disponibles pour le diagnostic ; leurs
fichiers non checkpointés ne sont pas réimportés automatiquement.

### Progression, annulation et erreurs

- Les événements natifs sont traduits dans les signaux `phase/status` déjà utilisés
  par la fenêtre. La lecture et les lignes sont bornées ; la progression ne
  sauvegarde pas de checkpoint.
- Les événements « réutilisée » sont émis dans l’ordre logique, même si seul l’ASR
  doit être recalculé alors que la diarisation est déjà valide.
- Dès que l’annulation est observée, le relais des résultats/progressions en attente
  cesse.
  Le superviseur tente une commande coopérative et ferme stdin, puis force l’arrêt
  de l’arbre si nécessaire. Sous Windows, l’appel à `taskkill` est borné avant repli
  sur l’arrêt direct du processus.
- Un événement terminal sans sortie du processus déclenche une erreur après trois
  secondes, suivie de l’arrêt. À l’inverse, une sortie sans événement terminal,
  un protocole invalide ou un code non nul empêche l’export.
- Les violations de partage Windows temporaires sont réessayées brièvement à la
  lecture/promotion et au checkpoint. Les échecs persistants restent visibles.
- Une erreur de nettoyage, de sauvegarde de l’état d’échec ou de notification ne
  doit pas masquer l’erreur initiale ; les incidents secondaires sont ajoutés en notes.

## Sélection explicite dans les interfaces

Après construction selon J2, depuis le dépôt préparé :

```bash
python -m transcrimoi transcribe chemin/media.wav \
  --output chemin/resultat.srt --work-dir chemin/nouveau-travail \
  --engine-build build/unified-engine/engine-build.json --json-events

python -m transcrimoi.gui \
  --engine-build build/unified-engine/engine-build.json
```

Les deux interfaces acceptent également `--models-dir chemin/modeles-partages`,
uniquement avec `--engine-build`. `verify-backend` accepte ces options pour
revérifier intégralement le runtime sélectionné. Ne pas pointer le mode unifié sur
un ancien dossier de travail : utiliser un nouveau dossier pour cette provenance.
La fenêtre calcule elle-même une identité de travail distincte.

Il s’agit des commandes Python de la branche, **pas d’options déjà proposées par
le ZIP public Windows**. Le cœur commun reste sans Qt ; la CLI actuelle
`--json-events` n’est toujours pas l’API externe `api --protocol-version 1` du plan.
Le transport portable d’annulation JSON depuis une application Electron reste à
finaliser avec cette API externe.

## Validation effectuée

### Tests avec inférence simulée, processus et disque réels

- Backend unifié : sélection, empreintes, pins, options, modèles configurables,
  refus des versions incompatibles et des sorties de dossier.
- Contrôleur : un seul worker pour les deux phases, checkpoints vérifiés par le
  double de test avant chaque ACK, reprise après échec de diarisation, réexport
  des neuf formats sans worker et recalcul ASR seul après corruption de son cache.
- Erreurs : mauvais résultat, taille erronée, lien symbolique, événement malformé
  ou tronqué, terminal absent, code non nul après terminal et worker qui ne sort pas.
- Annulation : pendant inférence, après checkpoint ASR et avec un worker ignorant
  les demandes d’arrêt ; absence de processus survivant contrôlée sous Linux.
- I/O : promotion temporairement verrouillée, checkpoint impossible, état d’échec
  impossible à écrire sans masquer l’erreur initiale.
- Qt : vrais threads, progression, annulation depuis la fenêtre et reprise après
  un échec en conservant la transcription. La vérification du backend est simulée
  dans ces tests de fenêtre, pas présentée comme une analyse de modèles réelle.

Le double est explicitement nommé dans `tests/tools/fake_unified_engine.py` et
`fake_unified_backend.py` ; aucun code produit ne les importe.

### Essais avec le vrai moteur et les vrais modèles

`NativeEngineJobTests` ajoute des essais opt-in au niveau du **contrôleur produit** :

- chaîne complète sur la fixture parlée amont, JSON de mots/tours/segments et SRT
  identiques à ceux du pipeline à deux CLI ;
- réexport du même résultat sans nouveau lancement natif ;
- refus de réutiliser le dossier de travail de l’ancien backend ;
- panne de ressource diarisation injectée après vérification, sans toucher aux
  modèles partagés : ASR validé conservé, puis lancement limité à la diarisation ;
- annulation après checkpoint ASR puis reprise réelle ;
- annulation pendant le chargement, sans publication ASR ;
- CLI complète dans un nouveau processus interdisant les imports de Qt et du GUI.

Ces tests utilisent `TRANSCRIMOI_TEST_ENGINE` et `TRANSCRIMOI_TEST_ENGINE_MODELS=1`.
Le manifeste est trouvé près du binaire ; on peut fournir explicitement
`TRANSCRIMOI_TEST_ENGINE_BUILD` s’il est ailleurs.

### Fenêtre Qt avec inférence réelle

Commande exécutée sous Linux, plateforme Qt `offscreen` :

```bash
QT_QPA_PLATFORM=offscreen python tests/tools/smoke_gui.py \
  --engine-build build/unified-engine/engine-build.json \
  --source vendor/parakeet.cpp/tests/fixtures/speech.wav \
  --output-dir tests/runs/unified-engine-j3-gui --timeout 120
```

Résultat : traitement terminé, progression ASR et diarisation reçue, **2 segments
exportés**, aucun mot sans locuteur. Rapport et captures sont locaux dans le dossier
d’essai, non publiés automatiquement. La durée observée de 2,636 s n’est pas un
benchmark ni un engagement de performance.

### Bilan de la suite

Suite complète exécutée avec les essais natifs réels activés : **311 tests,
2 ignorés, aucun échec**, dont les 17 tests natifs opt-in (worker et `Job`).
Les **3 tests CTest** de référence réussissent également. Le contrôle de séparation
des fichiers publiables ne relève aucune anomalie : modèles, médias, résultats et
captures locaux ne sont pas ajoutés aux sources.

## Restant à réaliser

- Finaliser l’API CLI externe versionnée : requête complète, capacités, résultat,
  erreurs, annulation JSON et fermeture de l’application hôte sur Windows/Electron.
- Qualifier le superviseur et le worker sous Windows et macOS, notamment les vrais
  chemins Unicode et les verrous persistants avec antivirus. Un test simulant un
  code WinError sous Linux ne remplace pas cette qualification.
- Packaging et diagnostic autonome avec le moteur commun, puis distribution test
  identifiable. La sélection par défaut et la release publique restent inchangées.
