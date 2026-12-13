# Moteur unifié — prototype natif J2 et premières parités

**Statut : expérimental, testé sous Linux uniquement.** Le prototype n’est pas
branché sur `Job`, la fenêtre Qt ou les paquets publics. Aucun changement de release
n’est effectué. Voir le [plan](../plan-moteur-natif-unifie.md), le
[contrat](../contrat-moteur-unifie.md) et le [premier relevé J1](moteur-unifie-j1.md).

## Modèles et référence

Les trois modèles ont été récupérés depuis un paquet autonome déjà installé,
copiés dans `models/` et vérifiés intégralement contre les tailles et SHA-256 du
verrou. Aucun retéléchargement ni changement de poids.

La référence native reste celle de J1 : parakeet.cpp
`2eac2e77d9c7ef8899f7a86a46e693ac5ac1a5cd`, GGML
`e705c5fed490514458bdd2eaddc43bd098fcce9b`, anciens binaires Linux inchangés.
Les médias de comparaison sont des fixtures amont et des compositions synthétiques,
pas des enregistrements utilisateur. Les médias, sorties et transcriptions restent
ignorés par Git dans `tests/runs/`.

## Implémentation

- `scripts/native/engine/` : cible C++17 `transcrimoi-engine`, liée directement à
  `parakeet`. Aucun lancement des anciens CLI par le nouveau moteur.
- `scripts/patches/0002-unified-engine-target.patch` : ajout CMake optionnel ; les
  sources restent suivies dans le dépôt Transcrimoi, pas cachées dans `vendor/`.
- `scripts/build_unified_engine.py` : construction séparée sous
  `build/unified-engine/`, sans remplacer `build/native` ni `build/backend.json`.
  Le manifeste `engine-build.json` trace binaire, sources, verrou et diffs natifs.
- `transcrimoi/engine_protocol.py` : validation, ordre des phases, acquittements,
  assemblage borné des lignes et refus d’un contrôle tronqué.
- `tests/tools/probe_unified_engine.py` : **client de test**, pas une seconde
  implémentation du contrôleur produit. Il vérifie schéma/taille/empreinte des
  résultats et enregistre ses checkpoints d’essai avant l’acquittement.

Le worker implémente les trois sélections de phases, les capacités sans modèles,
les événements, le contrôle stdin borné et le délai d’ACK. Les requêtes et commandes
sont analysées avec un vocabulaire JSON volontairement restreint aux types du
contrat : objets, tableaux, chaînes UTF-8 et entiers non négatifs sûrs. Les clés
dupliquées, Unicode invalide, champs imprévus, nombres hors limites, booléens et
flottants sont refusés. Ce parseur n’est pas destiné aux résultats de transcription.

L’ASR réutilise la voie C++ VAD/TDT instrumentée ; la diarisation réutilise les API
C de streaming en mode `model`. Les scopes RAII libèrent streams, modèles et poids,
puis le backend global à la frontière des phases. L’override des threads ASR n’est
pas propagé à la diarisation. Les algorithmes et groupes de décodage sont inchangés.

La publication native utilise un lien dur pour ne jamais écraser un résultat
existant ; le dossier de travail doit être sur un système local compatible
(NTFS/ext4/APFS usuels). Un `.part` éventuellement verrouillé peut rester sans
masquer l’erreur initiale. La supervision produit et ses réessais Windows restent
à intégrer au jalon J3/J4.

## Essais réels de parité

Chaque cas exécute d’abord les deux anciens CLI, puis le moteur commun. Les deux
JSON sont comparés après lecture JSON ; la même attribution/segmentation est
appliquée, puis les neuf exports sont comparés exactement.

| Cas | Durée audio | ASR et diarisation | Neuf exports |
|---|---:|---|---|
| `speech.wav` amont | 7,435 s | Identiques | Identiques |
| Silence synthétique | 40 s | Identiques | Identiques |
| `two_speakers.wav` amont répété trois fois | 70,815 s | Identiques | Identiques |
| 17 répétitions de parole séparées par 24 s de silence | 534,395 s | Identiques | Identiques |

Le dernier média produit **34 segments ASR**, vérifiés dans les événements : il
exerce donc le décodage en plusieurs groupes, au-delà de la limite de 16.
Ces identités ne démontrent ni la qualité linguistique ni la justesse des locuteurs
face à une référence humaine ; elles vérifient la conservation du comportement.

### Temps et mémoire : observations, pas benchmark

GNU time relève le pic RSS des processus, pas de l’application complète. Le client
échantillonne aussi le RSS du worker à `result_ready`, après libération des ressources
et avant ACK. Les temps sont des passes uniques, ordre fixe, cache disque et
ordonnanceur non contrôlés ; ne pas en conclure une accélération ou une régression
statistique. Le premier essai parlé a d’ailleurs été sensiblement plus lent que sa
répétition finale.

| Cas / build | Somme anciens CLI (s) | Worker (s) | Pic worker (Kio) | RSS après ASR (Kio) |
|---|---:|---:|---:|---:|
| Parole courte / final | 3,783 | 3,723 | 1 005 196 | 12 900 |
| Silence 40 s / initial | 2,505 | 2,184 | 937 572 | Non relevé |
| Parole 70,815 s / initial | 16,095 | 16,891 | 1 154 016 | Non relevé |
| 34 segments / final | 59,234 | 73,022 | 1 067 524 | 25 000 |

Ces échantillons montrent une libération importante avant diarisation dans les deux
cas mesurés, pas une garantie mémoire universelle ni une preuve d’absence de fuite
sur des traitements répétés.

Build initial : SHA-256
`16a5d6ca843826c383195f4c1e921c60f23d590868c233c01d7e1f2e0fb169fd`.
Build final de ce relevé : SHA-256
`fb902196e3759764cce8491f9976a0452ca0d9ed0fcf3cb8b70a2f29fb096fb3`.
La différence de code clarifie la phase des erreurs terminales. Le manifeste local
courant décrit les sources et empreintes du build final ; les rapports d’essai
conservent le SHA-256 du binaire effectivement utilisé.

Rapports locaux : `tests/runs/unified-engine-j2-{speech,speech-final,silence40,speakers-long,many-segments}/report.json`.
Ces fichiers ne sont pas inclus dans le dépôt ou une release.

## Tests du protocole natif

`tests/test_native_engine.py` comporte 12 tests opt-in, tous exécutés avec succès
sur le binaire final : 7 de requête/contrôle sans modèles et 5 utilisant les modèles
réels. Ils couvrent notamment :

- capacités sans modèles et requêtes Unicode, échappées ou UTF-8 ;
- formes invalides, dépassement de tailles, clés dupliquées et sorties existantes ;
- ACK prématuré, mauvaise exécution, fermeture du parent et délai d’ACK ;
- ASR seul, diarisation seule et enchaînement réel des deux ;
- échec du chargement diarisation **après** validation du résultat ASR ;
- conservation du checkpoint d’essai ASR et absence de recalcul lors d’un lancement
  explicitement limité à la diarisation.

Le contrôle d’événements Python compte désormais 22 tests, dont lignes fragmentées,
logs trop longs et événement final tronqué. La construction séparée a aussi ses
tests simulés de garde-fous et de traçabilité, distincts des compilations réelles.

## Reproduire les essais

Préparer les sources natives verrouillées et les modèles selon le guide existant.
Les modèles peuvent être recopiés depuis un paquet fiable, mais leurs empreintes
restent à vérifier contre `backend.lock.json`.

```bash
python scripts/build_unified_engine.py --jobs 4
python tests/tools/probe_unified_engine.py \
  --engine build/unified-engine/transcrimoi-engine/transcrimoi-engine \
  --source vendor/parakeet.cpp/tests/fixtures/speech.wav \
  --output-dir tests/runs/unified-engine-nouvel-essai
```

Le dossier de sortie doit être nouveau. Le WAV attendu est PCM 16 bits mono 16 kHz.
Sous MSVC, le chemin du binaire sera normalement
`build/unified-engine/transcrimoi-engine/Release/transcrimoi-engine.exe` ; sa
compilation et son exécution Windows restent à qualifier.

Tests explicites sous Linux :

```bash
TRANSCRIMOI_TEST_ENGINE="$PWD/build/unified-engine/transcrimoi-engine/transcrimoi-engine" \
TRANSCRIMOI_TEST_ENGINE_MODELS=1 \
python -m unittest -v tests.test_native_engine
```

Sans ces variables, les essais natifs optionnels sont ignorés, pas remplacés par
des simulations. Les tests de contrat Python restent exécutables sans modèle.

La suite complète a été exécutée avec les essais natifs réels activés : **276 tests,
2 ignorés, aucun échec**, plus les **3 tests CTest** de référence réussis. Une archive
source Python a aussi été construite et contrôlée : les sources C++/CMake du worker
y figurent, sans modèle, exécutable ou résultat local.

## Limites et suite

- Pas encore d’intégration dans `Job`, de reprise réelle avec `state.json`, de CLI
  externe versionnée ou de paquet autonome sans interface.
- Les checkpoints du probe sont des artefacts de test : aucune migration des
  anciens travaux ni aucun mécanisme produit de reprise n’est déclaré terminé.
- L’annulation native est coopérative aux points de contrôle. Un chargement ou
  calcul sans rappel doit toujours pouvoir être arrêté par le superviseur produit
  avec un délai borné. L’arrêt forcé, la fermeture abrupte et les verrous antivirus
  restent à tester de bout en bout avec le nouveau pipeline.
- Pas de compilation/essai Windows ou macOS effectué ici, ni d’essai Apex One.
  Les chemins Unicode réels des modèles et WAV doivent notamment être qualifiés.
- Le résultat de parité sur ces quatre cas n’autorise pas à remplacer les paquets
  publics. Prochaine étape : intégration contrôlée au jalon J3, puis packaging et
  qualification multiplateforme.
