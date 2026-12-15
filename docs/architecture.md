# Architecture de Transcrimoi

Transcrimoi transforme un média local en transcription sur CPU, sans compte ni
service distant. Fluid Speech Pro Q8_0 assure la reconnaissance, Silero détecte
la parole et Nemotron distingue les locuteurs, via parakeet.cpp/GGML.
La correction et l’exploitation des documents restent dans l’outil destinataire.

**Deux distributions à distinguer :** la release publique 0.5.0 utilise encore
les deux exécutables historiques ; la branche expérimentale propose un moteur
unifié et un launcher CLI/API. Les [résultats de validation](rapports/moteur-unifie.md)
ne constituent pas une migration de la release publique.

## Chaîne de traitement

```text
Interface Qt / CLI / API
  → contrôleur Python : intégrité, provenance et reprise
  → FFmpeg : WAV PCM mono 16 kHz, si nécessaire
  → inférence native : ASR + VAD, puis diarisation
  → Python : attribution des mots, segmentation et export
```

Les neuf [formats d’export](formats-export.md) proviennent du même résultat
interne ; le SRT SonalPi2 est le défaut. La chronologie du média est conservée.
La progression, l’annulation et les phases s’enchaînent sans intervention entre
transcription et diarisation.

L’inférence reste hors de Qt et du contrôleur pour isoler les crashs natifs :

- **Runtime historique** : un exécutable pour l’ASR/VAD, un autre pour la diarisation.
- **Runtime unifié** : un seul processus appelle directement les fonctions natives,
  sans lancer les anciens CLI. Les modèles et ressources ASR/VAD sont libérés,
  puis le backend et les réglages de threads sont réinitialisés avant diarisation.

FFmpeg reste un processus distinct. La libération séquentielle des modèles ne
garantit pas une mémoire totale bornée : l’audio et des coupes ASR restent chargés.

## Règles internes du moteur unifié

Ce protocole privé ne doit pas être utilisé directement par une application hôte.
L’[API CLI v1](api-cli.md) pilote toute la chaîne sans Qt ; son protocole, celui du
worker et le schéma des résultats ont des versions indépendantes.

Le contrôleur vérifie le moteur et les modèles avant lancement, puis :

1. Détermine les phases manquantes : ASR, diarisation ou les deux. Aucun worker
   n’est lancé si les deux résultats sont réutilisables.
2. Crée un `run_id` et un dossier propre `work/engine-runs/<run_id>/`.
3. Envoie une requête JSON UTF-8 : versions, identifiants, WAV validé, modèles,
   dossier de sortie et paramètres. Le worker refuse une requête incompatible.
4. Lit les événements versionnés et les diagnostics sur stderr, conservé sur disque.
   Les identifiants, séquences, phases et tailles sont contrôlés ; la progression
   ne contient pas de texte transcrit et ne valide aucun résultat.
5. À `result_ready`, valide le fichier annoncé, sa taille, son schéma et ses temps,
   le promeut atomiquement et enregistre son empreinte dans `state.json`.
6. **Envoie l’acquittement seulement après ce checkpoint.** Le worker peut alors
   passer à la phase suivante ; le succès exige un terminal cohérent et une sortie 0.

Un checkpoint enregistré reste réutilisable même si une annulation empêche ensuite
la livraison de l’acquittement. Un `.part`, un événement ou un résultat non enregistré
ne suffit jamais. Un échec de diarisation ne supprime pas l’ASR déjà validé.

L’annulation tente une commande coopérative, ferme stdin puis force l’arrêt de
l’arbre si nécessaire. Les lectures, files et attentes de contrôle sont bornées,
mais pas la durée d’inférence. Les erreurs de nettoyage ne masquent pas l’erreur
initiale. La sélection du runtime unifié ne déclenche aucun repli silencieux.

Les détails de messages et limites sont maintenus dans
[`engine_protocol.py`](../transcrimoi/engine_protocol.py),
[`engine_process.py`](../transcrimoi/engine_process.py) et les
[sources natives](../scripts/native/engine/main.cpp), avec leurs
[tests de protocole](../tests/test_engine_protocol.py) et de
[checkpoints](../tests/test_unified_job.py).

## Répartition des responsabilités

Les modules du produit sont sous `transcrimoi/` :

| Modules | Rôle |
|---|---|
| `gui.py` | Fenêtre, thread de travail et signaux Qt ; aucune inférence. |
| `__main__.py`, `api.py`, `api_protocol.py`, `api_io.py` | CLI et API versionnée sans Qt. |
| `job.py` | Orchestration, verrou de travail, validation et checkpoints. |
| `backend.py` | Sélection des runtimes, vérification des versions et empreintes. |
| `process.py`, `progress.py`, `engine_process.py`, `engine_protocol.py` | Sous-processus sans shell, progression, contrôle et arrêt. |
| `schema.py`, `assignment.py`, `srt.py`, `exports.py` | Validation, attribution, segmentation et restitution. |
| `storage.py`, `model_verification.py` | Empreintes, cache des contrôles et écritures atomiques. |
| `runtime.py`, `desktop_check.py`, `package_check.py` | Ressources source/gelées et diagnostics GUI/CLI. |

Le noyau n’importe ni Qt, ni `tests/`, ni `scripts/`, ni une pile Python d’inférence.

## Intégrité et reprise

Source, versions, binaires, modèles et paramètres participent à la provenance.
Une phase n’est reprise que si provenance, empreinte et contenu sont compatibles.
La reprise se fait entre les phases, jamais au milieu d’un calcul interrompu.
Les anciens checkpoints ne sont pas migrés automatiquement vers le moteur unifié.

Les sorties natives sont conservées et les marqueurs omis sont tracés. Les sources
et documents existants sont protégés ; la publication est atomique. Les règles
d’attribution et de chevauchement relèvent du [contrat SRT](contrat-srt.md).
Le JSON de travail permet reprise et réexport, pas la synchronisation de corrections.

## Construction et distribution

`backend.lock.json` fige les modèles, leurs empreintes, les commits natifs et les
options CPU. La préparation applique les correctifs versionnés de `scripts/patches/`
à la compilation, jamais au démarrage. Les manifestes tracent les sources corrigées
et les empreintes des binaires finaux.

Le packaging [historique](paquets-autonomes.md) et le
[packaging unifié](paquets-unifies.md) restent séparés. Le second fournit une GUI,
un launcher CLI/API et une seule copie du worker, de FFmpeg et des trois modèles.
Depuis Python, le moteur unifié est choisi avec `--engine-build` ; dans son paquet
gelé expérimental, il est le défaut. Les caches vont dans l’espace utilisateur,
jamais dans les ressources du paquet ; corpus et résultats locaux ne sont pas livrés.
Sous Windows, Inno Setup emballe le paquet testé pour une installation par utilisateur,
avec raccourcis et désinstallation, sans effacer ces données utilisateur.

Voir les [tests](../tests/README.md), les [composants tiers](composants-tiers.md)
et la [procédure de release](release.md). Un build réussi ne remplace ni les essais
sur postes propres ni la qualification des signatures et politiques antivirus.
