# Interface de bureau

Une seule fenêtre Qt permet de traiter un média à la fois, sans éditeur ni lecteur
intégré. Le traitement se fait sur CPU avec Fluid Speech Pro Q8_0, Silero et Nemotron.
Les [instructions d’installation](../README.md#installation-actuelle) concernent les
paquets autonomes ; Python, Qt, FFmpeg et les modèles y sont embarqués.

## Parcours utilisateur

1. Choisir ou déposer un fichier audio ou vidéo local.
2. Choisir l’un des [neuf formats de sortie](formats-export.md). Le SRT SonalPi2 est
   proposé par défaut ; survoler une option affiche un exemple de restitution.
3. Vérifier la destination proposée, puis cliquer **Transcrire**.
4. Suivre l’étape en cours, les jauges et le temps écoulé.
5. Ouvrir le dossier du résultat et importer le document dans l’outil choisi.

Un document existant n’est jamais écrasé par la fenêtre. La destination proposée
utilise un autre nom si nécessaire, et le noyau protège aussi contre une création
concurrente du fichier. Les champs sont désactivés pendant le traitement.

L’interface ne propose pas de choix de modèle, de langue ou de nombre de locuteurs.
Les formats sans étiquette de locuteur changent la restitution, pas le pipeline.
Les locuteurs sont des identifiants propres à chaque transcription, pas des personnes
reconnues entre plusieurs enregistrements.

## Progression, annulation et erreurs

- La barre globale compte les étapes terminées sur sept, y compris les étapes réutilisées.
- Pendant la transcription, le texte distingue les segments encodés des segments
  décodés. La petite jauge ne compte que les segments effectivement transcrits.
- Pendant la distinction des locuteurs, la jauge représente la durée audio analysée.
- Le chargement des modèles et la VAD initiale restent animés sans pourcentage.
- Ces mesures n’estiment pas précisément le temps restant. Les anciens moteurs
  restent utilisables avec la seule progression globale.

**Annuler** arrête le moteur et ses processus enfants. Les étapes déjà validées sont
conservées ; une phase native interrompue repart du début au prochain lancement.
Fermer pendant un traitement demande confirmation, puis attend l’arrêt sans bloquer
l’interface. Une erreur laisse accessibles les journaux et les détails complets.

Le message final distingue l’absence de parole, l’absence de texte exportable et les
tokens `<unk>` omis. Les sorties natives et les informations d’omission restent dans
le dossier de travail. Aucun texte n’est inventé pour remplacer ces marqueurs.

Voir le [protocole de progression](progression-traitement.md) et le
[contrat d’export SRT](contrat-srt.md).

## Données locales et reprise

Les checkpoints et journaux sont conservés dans le dossier de données local Qt de
l’application (`AppLocalDataLocation/work`), accessible depuis **Ouvrir les journaux**.
Ce dossier peut devenir volumineux et n’est pas nettoyé automatiquement.

L’identité d’une tâche dépend du contenu et du chemin du média, de la version de
l’application, du moteur, des modèles et des paramètres, pas du format ni du nom
de sortie. Un changement de format seul réutilise donc les phases compatibles ;
une mise à jour du moteur ou de l’application peut demander un nouveau calcul.
Les anciens résultats et les corrections faites dans un autre logiciel ne sont pas
réécrits ni synchronisés automatiquement.

Les caches de vérification des modèles d’un paquet autonome sont stockés dans le
cache utilisateur, jamais dans le bundle. Les binaires restent contrôlés par SHA-256
avant chaque tâche. Voir les [règles de vérification](../README.md#vérification-des-modèles).

## Développement et validation

La fenêtre lance `Job` dans un thread Qt et reçoit ses événements par signaux.
FFmpeg et les moteurs natifs restent des processus séparés ; le noyau n’importe pas Qt.
L’[architecture](architecture.md) décrit les responsabilités des modules.

Les commandes développeur sont dans le [README](../README.md#développement-depuis-les-sources)
et le [guide des tests](../tests/README.md). Les diagnostics embarqués et leurs limites
sont décrits avec les [paquets autonomes](paquets-autonomes.md).

Les anciens essais Ultra, les chemins temporaires et les tableaux historiques sont
conservés dans le [rapport de validation de l’interface](rapports/validation-interface.md).
Ils ne constituent pas une qualification de la release courante.
