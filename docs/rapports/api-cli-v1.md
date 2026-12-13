# API CLI v1 — essais Python, Node et moteur réel

**Portée : premiers essais de la branche sous Linux/WSL2, pas la release publique.**
Les résultats ci-dessous précèdent les paquets autonomes Windows/macOS. Leur
qualification ultérieure est résumée dans le [bilan du moteur unifié](moteur-unifie.md).
L’intégration documentaire dans SonalPi reste hors périmètre.

Voir le [contrat API courant](../api-cli.md) et l’[architecture](../architecture.md).

## Implémentation

- `transcrimoi/api_protocol.py` : requête v1, chemins, limites et commande cancel.
- `transcrimoi/api_io.py` : contrôle stdin pendant le calcul, sortie NDJSON avec
  queue bornée et traitement de la fermeture des canaux.
- `transcrimoi/api.py` : capacités sans modèles, sélection du runtime unifié,
  adaptation des événements du vrai `Job`, descripteurs des résultats et erreurs.
- `transcrimoi/__main__.py` : routage explicite du sous-programme `api`, sans
  changer la CLI classique ou le backend par défaut de la fenêtre.
- `examples/sonalpi-cli-client.mjs` : hôte Node/Electron d’exemple, avec capacités,
  lecture fragmentée, contrôle, résultat vérifié après terminal et sortie 0.

L’API externe n’expose pas les acquittements du worker. Ses identifiants, séquences,
versions et codes sont distincts. Les résultats neutres sont copiés dans un dossier
propre à l’invocation pour ne pas dépendre d’un réexport ultérieur du travail.

Les SHA-256 des modèles, médias et résultats peuvent désormais vérifier une
annulation entre les blocs lus. Une annulation ne mémorise pas une empreinte
partielle comme une vérification réussie. Les appels sans callback conservent le
comportement existant et ses tests.

## Tests sans modèles, avec processus réels

`tests/test_api_protocol.py` couvre : requêtes, mauvais types/versions/champs,
chemins et séparation du travail, Unicode/JSON invalides, tailles, contrôle
fragmenté, EOF, séquences de sortie, terminal unique et queue bornée. Les capacités
et les erreurs d’arguments sont testées sans runtime installé.

`tests/test_api.py` pilote de vrais processus API et FFmpeg avec un **backend
d’inférence explicitement simulé**. Les essais vérifient :

- réception d’une mesure pendant que le worker attend encore un signal de test,
  avant toute publication de résultat : preuve que le flux n’est pas différé à la fin ;
- annulation JSON pendant la diarisation, conservation de l’ASR et reprise limitée
  à la diarisation, avec nouvel identifiant API ;
- EOF du contrôle et commande d’une autre exécution ;
- refus d’un document existant et du repli sur l’ancien backend ;
- copies de résultat distinctes et réexport sans nouveau worker ;
- hôte qui cesse de lire stdout ou le ferme : sortie bornée et aucun worker actif ;
- disparition brutale du processus hôte, sans nettoyage Python : sous Linux le
  contrôleur et le worker cessent de tourner, sans export publié.

Le test de disparition accepte une entrée `/proc` zombie en attente du parent
système : elle ne représente plus un calcul actif. Ces observations Linux ne
remplacent pas des essais de politique Apex One ou de Job Objects Windows.

## Client Node/Electron d’exemple

`tests/test_node_api_client.py` utilise le véritable adaptateur `.mjs` contre
l’API en processus, avec inférence simulée :

- négociation des capacités puis réception des progressions ASR et diarisation ;
- annulation et déconnexion par stdin, sans signal POSIX ;
- refus d’importer une copie de résultat dont le contenu a changé après l’annonce,
  même si le serveur s’est terminé avec code 0.

Le client utilise des buffers de lignes bornés et décode l’UTF-8 une fois la ligne
complète. Les retours `data` de Node ne sont pas pris pour des lignes JSON.
Les deux canaux stdout/stderr sont drainés. Le résultat est lu seulement après
terminal et sortie normale, avec contrôle du namespace de l’exécution, taille,
SHA-256 et schéma.

Ce client n’importe pas de document dans un véritable projet SonalPi : cette
adaptation appartient au logiciel hôte. Il ne remplace pas non plus sa stratégie
complète de supervision/arrêt forcé en cas de binaire non conforme.

## Essais avec vrais modèles

Les trois nouveaux essais opt-in de `NativeEngineJobTests` vérifient :

1. API Python complète dans un processus qui interdit les imports de Qt : les
   deux phases émettent leur progression et le JSON annoncé est vérifiable.
2. Commande d’annulation API pendant le chargement du worker réel : arrêt avec
   code 130, seul l’audio reste checkpointé, pas d’export.
3. Adaptateur Node d’exemple contre le vrai processus API et le vrai worker :
   capacités, progression, sortie normale et lecture du JSON neutre validé.

Ils utilisent le même runtime et les mêmes modèles verrouillés que les essais de
parité du prototype, sans changer les poids, paramètres ou algorithmes.

### Trace conservée localement

Une invocation supplémentaire a été exécutée via :

```bash
node tests/tools/node_api_probe.mjs /chemin/absolu/python \
  '["-m","transcrimoi"]' /chemin/absolu/request.json
```

La requête visait la fixture parlée amont de 7,435 s. Rapport local :
`tests/runs/unified-engine-api-node/report.json`.

Résultat : **21 événements reçus**, progression de chargement, décodage et
diarisation, terminal `completed`, résultat de schéma 1, **23 mots et 2 segments**.
La mesure diarisation finale est proche de la durée totale mais non exactement
égale à cause de sa grille/du flottant ; l’événement de phase terminée est distinct.

La trace, les requêtes à chemins locaux, médias, transcriptions et copies de
résultat ne sont pas inclus dans Git ou une release.

## Vérification finale

Suite complète exécutée avec le worker réel, les modèles et Node activés :
**336 tests, 2 ignorés, aucun échec**. Les **3 tests CTest** de référence réussissent
également. La syntaxe du client `.mjs` et la séparation des fichiers publiables
ont été contrôlées sans anomalie. Une archive source a également été construite et
inspectée : API, client Node et sources natives inclus, sans modèle, exécutable ou
résultat local. La release publique reste inchangée.

## Limites et prochaines étapes

- Qualification des pipes, encodages, fermeture de l’hôte et processus natifs sur
  Windows et macOS. Le code portable est présent, mais seuls les essais Linux
  ci-dessus ont été exécutés dans cet environnement.
- Launcher CLI autonome sans Python installé, packaging des dépendances et tests
  du paquet depuis un processus Node. Le ZIP GUI public n’expose pas encore l’API.
- Intégration dans le main Electron de SonalPi, validation de ses IPC, présentation
  des compteurs et import dans son modèle documentaire.
- Signature, réputation et traitement des détections antivirus restent des sujets
  séparés ; cette API ne désactive ni ne contourne l’antivirus.
